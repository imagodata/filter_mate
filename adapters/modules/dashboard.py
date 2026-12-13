"""The dashboard of AGENT kept by a project of 5.1 (``FilterMateAgent/widgets``) becomes a custom panel when it opens.

What its widgets applied stays on their layers as it is: the panel made holds it (core/modules/dashboard.py). The old
entry goes only once the panel is saved; a project that cannot take one more panel keeps it, as it was.
"""
import logging

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.widgets import layer_conditions, parse, recomposed, reflected
from ...core.modules import model
from ...core.modules.cross import fingerprint
from ...core.modules.dashboard import dashboard_panel
from ..agent.agent_widgets import filter_of, quote_field, value_quoter
from . import store

logger = logging.getLogger("FilterMate.Modules")

SCOPE, KEY = "FilterMateAgent", "widgets"


def _title(widgets, layers):
    """The name of the layer of the widgets when they have one, else « Dashboard », as the dashboard was titled."""
    layer_ids = list(dict.fromkeys(widget["layer_id"] for widget in widgets))
    if len(layer_ids) == 1:
        layer = layers.get(layer_ids[0])
        name = layer.name() if layer is not None else widgets[0].get("layer_name", "")
        if name.strip():
            return name
    return QCoreApplication.translate("AgentWidgets", "Dashboard")


def convert(project=None) -> bool:
    """Make the widgets of the dashboard of ``project`` one custom panel, applying by itself, holding what they apply.

    Run again, it makes nothing more: the entry is gone, or a panel holds those widgets already (the entry alone goes).

    Returns:
        Whether the project changed (a panel made, or the entry of a panel made before taken away): to be saved.
    """
    project = QgsProject.instance() if project is None else project
    stored, _found = project.readEntry(SCOPE, KEY, "")
    widgets = parse(stored)
    if not widgets:
        return False  # none, or none this version can read: what is there stays
    if not store.writable(project):
        logger.warning("The dashboard of this project was not made a custom panel: its panels use a newer format.")
        return False
    layers = {}
    for layer_id in dict.fromkeys(widget["layer_id"] for widget in widgets):
        layer = project.mapLayer(layer_id)
        if isinstance(layer, QgsVectorLayer):
            layers[layer_id] = layer
    applied = {}
    for layer_id, layer in layers.items():
        # A condition its layer no longer holds is let go, as the dashboard did when the filter changed; the others are
        # what the panel holds there, taken out of the filter by its next pass (core/modules/pass_state.py).
        words, quote = filter_of(layer), value_quoter(layer)
        widgets = reflected(widgets, layer_id, words, quote_field, quote)
        own = layer_conditions(widgets, layer_id, quote_field, quote)
        if own:
            applied[layer_id] = {"print": fingerprint(layer.subsetString() or ""), "conditions": own,
                                 "base": recomposed(words, own, ())}
    modules = store.read_modules(project)
    try:
        module = dashboard_panel(modules, widgets, _title(widgets, layers), applied)
    except model.ModuleError as exc:
        logger.warning("The dashboard of this project was not made a custom panel (%s): its widgets stay in the "
                       "project until a panel is deleted and the project opened again.", exc)
        return False
    if module is not None:
        wanted = model.with_module(modules, module)
        if not store.write_modules(wanted, project) and store.read_modules(project) != wanted:
            logger.warning("The dashboard of this project could not be saved as a custom panel: it stays as it was.")
            return False
        logger.info("The dashboard of this project is the custom panel %s (%s).", module["title"], module["id"])
    project.removeEntry(SCOPE, KEY)
    return True
