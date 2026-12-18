# -*- coding: utf-8 -*-
"""« Duo undone: Undo », for a few seconds, when the chain of the splitter makes a duo that undoes another one.

Simon, 18/12/2026 (question 10 of the audit of the hybrid panels): no question before the link, the click stays one
click; when the new duo takes a panel from the duo it was in, the upper panel says so with « Undo », which gives back
the duos as they were (``core/modules/duo_links.py``). The Undo of the bar stays for filters.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from qgis.PyQt.QtCore import QCoreApplication

from ...core.modules import duo_links, model
from ...core.modules.duos import FILTERING
from ..layout.section_registry import REGISTRY
from ..widgets.undo_line import offer_undo


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def said(broken: Sequence[duo_links.Pair], titles: Dict[str, str]) -> str:
    """What the upper panel says of the duos undone."""
    def name(key: str) -> str:
        if key == FILTERING:
            section = REGISTRY.get(FILTERING)
            return section.title if section is not None else "FILTERING"
        return titles.get(key, key)
    return " ".join(_tr("Duo undone: “{upper}” and “{lower}”.").format(upper=name(upper), lower=name(lower))
                    for upper, lower in broken)


def offer(controller: Any, module_id: str, before: List[Dict[str, Any]], after: Optional[List[Dict[str, Any]]],
          broken: Sequence[duo_links.Pair]) -> Any:
    """The line over the panel ``module_id`` once the chain made it a duo: ``before`` and ``after`` the panels as they
    were and as they are saved, ``broken`` the duos it undid. None when nothing was undone or the panel is gone."""
    tab = controller.tab(module_id)
    if not broken or not isinstance(after, list) or tab is None:
        return None
    made = duo_links.links(after)

    def undo() -> str:
        if controller.working():
            return _tr("Wait for filtering to finish.")
        editor = getattr(controller._dock, "_fm_layout_editor", None)
        if editor is not None and editor.editing:
            return _tr("Finish editing the panel first.")
        current = controller.modules()
        if duo_links.links(current) != made:
            return _tr("Nothing to undo: the duos changed since.")
        try:
            controller.save(duo_links.with_links_of(current, before))
        except model.ModuleError as exc:
            return str(exc)
        sections = getattr(controller._dock, "_fm_sections", None)
        if sections is not None:
            sections.refresh_rails()
        return ""
    return offer_undo(tab, said(broken, {module["id"]: module["title"] for module in before}), undo)
