# -*- coding: utf-8 -*-
"""The duos « + » and the agent offer for the open project (``core/modules/ready_duos.py``), and what makes them.

Read-only until ``add_links``: nothing of the project changes by reading it. On the main thread and bounded, as the
profile it starts from (``project_profile.read_project``).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Sequence, Tuple

from qgis.core import QgsProject, QgsRelation

from ...core.modules import model, ready_duos
from ...core.modules.apply_plan import settings
from ...core.modules.errors import WidgetError
from ...core.modules.facets import Link
from . import links
from .project_profile import read_project
from .rows import create_row
from .store import read_modules

logger = logging.getLogger("FilterMate.Modules")

BUDGET = 1.5  # seconds of the main thread for the keys and the values of the links guessed, after the profile
MOST_VALUES = 100000  # the values of a key compared with those of a field that looks like it


def _style_field(layer: Any) -> str:
    """The field the layer is coloured by on the map; "" for none, or an expression."""
    renderer = layer.renderer()
    name = renderer.classAttribute() if hasattr(renderer, "classAttribute") else ""
    index = layer.fields().lookupField(name.strip('"')) if name else -1
    return layer.fields().at(index).name() if index >= 0 else ""


def _hints(layer: Any) -> ready_duos.Hints:
    try:
        return ready_duos.Hints(_style_field(layer), layer.displayField() or "")
    except (AttributeError, RuntimeError):
        return ready_duos.Hints()


def _keys(layers: Sequence[Any], deadline: float, clock: Callable[[], float]) -> Dict[str, str]:
    """``{layer: its unique key field}``; a key to prove by reading the layer is left out once the time is up."""
    from ..qgis.source_capability_probe import stable_key_for_layer
    found = {}
    for layer in layers:
        try:
            key = stable_key_for_layer(layer, scan=clock() < deadline)
        except RuntimeError:  # deleted meanwhile
            continue
        if key.is_field:
            found[layer.id()] = key.name
    return found


def _holds(link: Link, project: QgsProject) -> bool:
    """Whether every value of the child is one of the parent: what their names say, checked."""
    parent, child = project.mapLayer(link.parent), project.mapLayer(link.child)
    values = []
    for layer, name in ((child, link.child_field), (parent, link.parent_field)):
        index = layer.fields().lookupField(name) if layer is not None else -1
        if index < 0 or not 0 <= layer.featureCount() <= MOST_VALUES:  # -1: a count the provider does not know
            return False
        values.append({str(value) for value in layer.uniqueValues(index) if value is not None and str(value) != "NULL"})
    return len(values[0]) > 1 and values[0] <= values[1]


def offers(project: Any = None, current: str = "", limit: int = ready_duos.MOST_OFFERS, modules: Any = None,
           clock: Callable[[], float] = time.monotonic) -> List[ready_duos.Offer]:
    """The duos to offer for ``project`` (the open one by default), as « + » and the agent show them.

    Args:
        current: The id of the layer the user works on.
        modules: The panels it has; None to read them.
    """
    project = QgsProject.instance() if project is None else project
    read = read_project(project)
    layers = [layer for layer in (project.mapLayer(own.layer_id) for own in read.layers) if layer is not None]
    deadline = clock() + BUDGET
    local = {own.layer_id for own in read.layers if not own.remote}
    keys = {own.layer_id: own.key for own in read.layers if own.key}
    keys.update(_keys([layer for layer in layers if layer.id() in local and layer.id() not in keys], deadline, clock))
    known = links.between(layers, project)
    sure, named = ready_duos.guessed([own for own in read.layers if not own.remote and not own.protected], known, keys)
    pairs = {frozenset((link.parent, link.child)) for link in sure}
    for link in named:
        if clock() > deadline:
            break
        if frozenset((link.parent, link.child)) in pairs:
            continue  # one link between two layers: the first field that holds
        try:
            if _holds(link, project):
                sure.append(link)
                pairs.add(frozenset((link.parent, link.child)))
        except RuntimeError:
            continue
    return ready_duos.offers(read, known, {layer.id(): _hints(layer) for layer in layers}, keys,
                             read_modules(project) if modules is None else modules, current, limit, guesses=sure)


def add_links(found: Sequence[Link], project: Any = None) -> List[str]:
    """Write links the user confirmed as relations of the project (its properties, « Relations »): their ids."""
    project = QgsProject.instance() if project is None else project
    manager, made = project.relationManager(), []
    try:
        for link in found:
            if link in links.declared(project):
                continue
            parent, child = project.mapLayer(link.parent), project.mapLayer(link.child)
            if parent is None or child is None:
                raise model.ModuleError("A layer of this link is no longer in the project.")
            relation = QgsRelation()
            relation.setId(f"filtermate_{link.parent}_{link.child}_{link.child_field}")
            if manager.relation(relation.id()).isValid():
                continue  # written before, by another field pair: the project keeps its own
            relation.setName(f"{child.name()} → {parent.name()}")
            relation.setReferencedLayer(link.parent)
            relation.setReferencingLayer(link.child)
            relation.addFieldPair(link.child_field, link.parent_field)
            if not relation.isValid():
                # validationError: QGIS 3.28 and later
                raise model.ModuleError(getattr(relation, "validationError", str)() or "This link is not valid.")
            manager.addRelation(relation)
            made.append(relation.id())
    except Exception:
        drop_links(made, project)  # none of them, or all
        raise
    return made


def drop_links(made: Sequence[str], project: Any = None) -> None:
    """Take back the links ``add_links`` wrote, when their panels could not be made."""
    project = QgsProject.instance() if project is None else project
    for name in made:
        project.relationManager().removeRelation(name)


def _filled(modules: List[Dict[str, Any]], module: Dict[str, Any], widgets: Sequence[Dict[str, Any]],
            words: Callable[[str], str], project: Any) -> List[Dict[str, Any]]:
    """``modules`` with the panel ``module`` and its widgets; a widget its layer cannot have is left out."""
    candidates = model.with_module(modules, module)
    for widget in widgets:
        args = dict(widget)
        title = args.get("title", "")
        args["title"] = ready_duos.said(title, words) if isinstance(title, tuple) else title
        if args.get("card"):
            args["card"] = words(args["card"])
        try:
            row = create_row(candidates, module["id"], project=project, **args)
        except WidgetError as error:
            logger.info("Ready duo: a widget left out (%s)", error)
            continue
        candidates = model.with_row(candidates, module["id"], row)
    return candidates


def panels(modules: Sequence[Dict[str, Any]], duos: Sequence[ready_duos.Duo], words: Callable[[str], str] = str,
           project: Any = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """``modules`` with the panels of ``duos``, each pair opening together; then the ids of the upper ones.

    Raises:
        model.ModuleError: No room for them, or no widget could be made.
    """
    project = QgsProject.instance() if project is None else project
    candidates, uppers = list(modules), []
    for duo in duos:
        kept, ids = candidates, []
        for place, widgets in (("bottom", duo.below), ("top", duo.above)):
            module = model.make_module(kept, duo.named(words), place)
            module["applied_settings"] = settings(dict(module, rows=[]))
            kept = _filled(kept, module, widgets, words, project)
            ids.append(module["id"])
        rows = {module["id"]: module["rows"] for module in kept}
        if all(rows[name] for name in ids):  # half a duo is none
            candidates = model.with_duo(kept, ids[1], ids[0])
            uppers.append(ids[1])
    if not uppers:
        raise model.ModuleError("None of these panels could be made from the layers as they are.")
    return candidates, uppers


