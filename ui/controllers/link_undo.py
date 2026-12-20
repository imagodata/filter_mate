# -*- coding: utf-8 -*-
"""« Duo undone: Undo », for a few seconds, when the chain of the splitter makes a duo that undoes another one.

Simon, 18/12/2026 (question 10 of the audit of the hybrid panels): no question before the link, the click stays one
click; when the new duo takes a panel from the duo it was in, the upper panel says so with « Undo », which gives back
the duos as they were (``core/modules/duo_links.py``), and each half its row of tabs when the chain had joined
them (20/12/2026). The Undo of the bar stays for filters.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication

from ...core.modules import duo_links, model
from ...core.modules.duos import FILTERING
from ..layout.section_registry import REGISTRY
from ..widgets.undo_line import Later, not_undone, offer_undo

logger = logging.getLogger("FilterMate")


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def _panels(modules: Sequence[Dict[str, Any]]) -> Dict[str, Tuple[Any, Any]]:
    """Each panel by its id, with what tells it from a panel made since in its place: its stack and its title."""
    return {module["id"]: (module.get("place"), module.get("title")) for module in modules}


def said(broken: Sequence[duo_links.Pair], titles: Dict[str, str]) -> str:
    """What the upper panel says of the duos undone."""
    def name(key: str) -> str:
        if key == FILTERING:
            section = REGISTRY.get(FILTERING)
            return section.title if section is not None else "FILTERING"
        return titles.get(key, key)
    return " ".join(_tr("Duo undone: “{upper}” and “{lower}”.").format(upper=name(upper), lower=name(lower))
                    for upper, lower in broken)


def _parted(view: Any) -> bool:
    """Each half of the dock has its own row of tabs (``DuoView.apart``)."""
    try:
        return view is not None and bool(view.apart)
    except RuntimeError:  # the dock went away
        return False


def offer(controller: Any, module_id: str, before: List[Dict[str, Any]], after: Optional[List[Dict[str, Any]]],
          broken: Sequence[duo_links.Pair]) -> Any:
    """The line over the panel ``module_id`` once the chain made it a duo: ``before`` and ``after`` the panels as they
    were and as they are saved, ``broken`` the duos it undid. None when nothing was undone or the panel is gone."""
    tab = controller.tab(module_id)
    if not broken or not isinstance(after, list) or tab is None:
        return None
    made, panels = duo_links.links(after), _panels(after)
    sections = getattr(controller._dock, "_fm_sections", None)
    view = getattr(sections, "view", None)
    # Each half had its row: the chain that links them joins the halves just after (``DuoView.pull``). Undo parts them
    # again, as they were (Simon, 20/12/2026)
    parted = _parted(view)

    def undo() -> str:
        if controller.working():
            return Later(_tr("Wait for filtering to finish."))
        editor = getattr(controller._dock, "_fm_layout_editor", None)
        if editor is not None and editor.editing:
            return Later(_tr("Finish editing the panel first."))
        current = controller.modules()
        # A panel removed, moved to the other stack or made again under a freed id: the duos of then mean other panels
        if duo_links.links(current) != made or _panels(current) != panels:
            return _tr("Nothing to undo: the duos changed since.")
        restored = duo_links.with_links_of(current, before)
        left = controller._zone_left(current, restored)  # as ``link``: a zone that only the duo of now reads stays
        if left is not None:
            return _tr("Not linked: “{panel}” would lose its zone, which “{mate}” reads.").format(
                panel=left[0], mate=left[1])
        try:
            saved = controller.save(restored)
        except model.ModuleError as exc:
            return str(exc)
        if saved is None:  # the project loads or closes: nothing was written
            return not_undone()
        if sections is not None:
            try:
                sections.refresh_rails()
            except Exception:  # the duos are back: a rail drawn late is not a failed Undo
                logger.warning("Rails not refreshed after the Undo of a duo", exc_info=True)
        if parted and not _parted(view):
            try:
                view.set_apart(True)  # what shows stays, each half with its row again
            except Exception:  # the duos are back: halves joined still are not a failed Undo
                logger.warning("Halves not parted again after the Undo of a duo", exc_info=True)
        return ""
    return offer_undo(tab, said(broken, {module["id"]: module["title"] for module in before}), undo)
