"""The dashboard of AGENT kept by a project of 5.1 (``FilterMateAgent/widgets``) becomes a custom panel when it opens.

What its widgets applied stays on their layers as it is: the panel made holds it (core/modules/dashboard.py). Only what
a panel holds leaves the old entry, once that panel is saved: a widget whose layer is unavailable (its source missing:
its filter cannot be read) or that this version cannot read stays there, for an opening after; a project that cannot
take one more panel keeps it whole, as it was.
"""
import json
import logging
from typing import NamedTuple

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.widgets import MAX_WIDGETS, conjuncts, dumps, parse, recomposed, reflected, widget_conditions
from ...core.modules import model
from ...core.modules.cross import fingerprint
from ...core.modules.dashboard import dashboard_panel
from ..agent.agent_widgets import filter_of, quote_field, quote_value, value_quoter
from . import store

logger = logging.getLogger("FilterMate.Modules")

SCOPE, KEY = "FilterMateAgent", "widgets"


class Conversion(NamedTuple):
    """What a conversion changed in the project, to be saved."""

    title: str  # the panel made; "" when the widgets found were those of a panel made of them before
    kept: int  # the widgets left in the old entry, for an opening after (their layer unavailable, or unreadable)


def _title(widgets, layers):
    """The name of the layer of the widgets when they have one, else « Dashboard », as the dashboard was titled."""
    layer_ids = list(dict.fromkeys(widget["layer_id"] for widget in widgets))
    if len(layer_ids) == 1:
        layer = layers.get(layer_ids[0])
        name = layer.name() if layer is not None else widgets[0].get("layer_name", "")
        if name.strip():
            return name
    return QCoreApplication.translate("AgentWidgets", "Dashboard")


def _layer(project, widget):
    """The layer of a widget as its row finds it in a panel (``store.layer_of``: by its id, else by its name when one
    layer alone bears it), and whether that is sure.

    Returns:
        ``(layer, True)``; ``(None, True)`` when no layer of the project is it any more (nothing there to hold);
        ``(None, False)`` when it is there but unavailable: QGIS keeps a layer whose source is missing, and gives
        its filter as empty until the source is found again.
    """
    found = project.mapLayer(widget["layer_id"])
    if not isinstance(found, QgsVectorLayer):
        named = project.mapLayersByName(widget["layer_name"]) if widget["layer_name"] else []
        found = named[0] if len(named) == 1 and isinstance(named[0], QgsVectorLayer) else None
    if found is None:
        return None, True
    return (found, True) if found.isValid() else (None, False)


def _quoting(widget, layer, held):
    """How the values of ``widget`` are quoted in the filter of its layer (``held``, its conditions): in the dialect of
    its provider, as the panels and the dashboard of 2026-12-10 on write them, else as QGIS quotes them, as the
    dashboard of 5.1 did (backslashes, line ends and tabs escaped); the first when the filter holds neither (the
    condition is let go)."""
    for quote in (value_quoter(layer), quote_value):
        conditions = widget_conditions(widget, quote_field, quote)
        if conditions and all(part in held for part in conditions):
            return quote
    return value_quoter(layer)


def convert(project=None):
    """Make the widgets of the dashboard of ``project`` one custom panel, applying by itself, holding what they apply.

    Run again, it makes nothing more: the entry is gone, or the widgets it holds are those of a panel made of them
    before (they alone leave the entry).

    Returns:
        A ``Conversion`` when the project changed (a panel made, or widgets of a panel made before taken out of the
        old entry): to be saved; None when it did not.
    """
    project = QgsProject.instance() if project is None else project
    stored, _found = project.readEntry(SCOPE, KEY, "")
    try:
        items = json.loads(stored) if stored else []
    except (ValueError, RecursionError):
        items = []
    if not isinstance(items, list) or not parse(stored):
        return None  # none, or none this version can read: what is there stays
    if not store.writable(project):
        logger.warning("The dashboard of this project was not made a custom panel: its panels use a newer format.")
        return None
    read, widgets, kept, layers = [], [], [], {}
    for item in items:
        # Each widget as the dashboard read it (core.agent.widgets.parse): the first ones, each id once
        widget = (parse(dumps([item])) or [None])[0] if len(read) < MAX_WIDGETS else None
        layer, sure = _layer(project, widget) if widget is not None else (None, False)
        if widget is None or not sure or any(other["id"] == widget["id"] for other in read):
            kept.append(item)
            continue
        read.append(widget)
        if layer is not None:  # its row names the layer found, by its name when its id was another
            layers[layer.id()] = layer
            widget = dict(widget, layer_id=layer.id())
        widgets.append(widget)
    if not widgets:
        logger.warning("The dashboard of this project was not made a custom panel: its layers are unavailable, or "
                       "this version cannot read its widgets. It stays in the project as it was.")
        return None
    applied = {}
    for layer_id, layer in layers.items():
        # A condition its layer no longer holds is let go, as the dashboard did when the filter changed; the others are
        # what the panel holds there, taken out of the filter by its next pass (core/modules/pass_state.py).
        words, own = filter_of(layer), []
        held = set(conjuncts(words))
        for index, widget in enumerate(widgets):
            if widget["layer_id"] == layer_id:
                quote = _quoting(widget, layer, held)
                widgets[index] = widget = reflected([widget], layer_id, words, quote_field, quote)[0]
                own += widget_conditions(widget, quote_field, quote)
        if own:
            applied[layer_id] = {"print": fingerprint(layer.subsetString() or ""), "conditions": own,
                                 "base": recomposed(words, own, ())}
    modules = store.read_modules(project)
    try:
        module = dashboard_panel(modules, widgets, _title(widgets, layers), applied, read, store.retired())
    except model.ModuleError as exc:
        if len(modules) >= model.MAX_MODULES:
            logger.warning("The dashboard of this project was not made a custom panel (%s): its widgets stay in the "
                           "project until a panel is deleted and the project opened again.", exc)
        else:
            logger.warning("The dashboard of this project was not made a custom panel (%s): its widgets stay in the "
                           "project as they were.", exc)
        return None
    if module is not None:
        if not store.add_module(module, project):
            logger.warning("The dashboard of this project could not be saved as a custom panel: it stays as it was.")
            return None
        logger.info("The dashboard of this project is the custom panel %s (%s).", module["title"], module["id"])
    if kept:
        logger.warning("%d widget(s) of the dashboard of this project stay in it: their layer is unavailable, or this "
                       "version cannot read them. They become a panel when the project is opened with them readable.",
                       len(kept))
        project.writeEntry(SCOPE, KEY, json.dumps(kept, ensure_ascii=False, sort_keys=True))
    else:
        project.removeEntry(SCOPE, KEY)
    return Conversion(module["title"] if module is not None else "", len(kept))
