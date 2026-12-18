# -*- coding: utf-8 -*-
"""The duos « + » and the agent offer for the open project (``core/modules/ready_duos.py``), and what makes them.

Read-only until ``add_links``: nothing of the project changes by reading it. On the main thread and bounded, as the
profile it starts from (``project_profile.read_project``).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Collection, Dict, FrozenSet, List, Optional, Sequence, Tuple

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
# {(the ids of the layers asked, the links between them): the links guessed between them}: their values are read once
_GUESSED: Dict[Tuple[FrozenSet[str], FrozenSet[Link]], Tuple[Link, ...]] = {}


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


def _guessing(project: QgsProject, clock: Callable[[], float],
              only: Optional[Collection[str]] = None) -> Tuple[Any, List[Any], Dict[str, str], List[Link], List[Link]]:
    """(the profile of ``project``, its layers, their keys, the links between them, the links guessed between them
    and checked on their values); of the layers ``only`` names when given."""
    read = read_project(project, only=only)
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
    return read, layers, keys, known, sure


def guesses(project: Any = None, layers: Optional[Collection[str]] = None,
            clock: Callable[[], float] = time.monotonic) -> List[Link]:
    """The links two layers of ``project`` (the open one by default) have by the names and the values of their fields,
    that neither the project nor their database declares: never followed until the user confirms one (« + », the map
    of the relations). One at most between two layers.

    Args:
        layers: The ids of the layers to guess between; None for those of the project (``project_profile``).
    """
    project = QgsProject.instance() if project is None else project
    return _guessing(project, clock, layers)[4]


def guessed_between(layers: Sequence[Any], project: Any = None) -> Tuple[Link, ...]:
    """``guesses`` between ``layers``, read again only for other layers or other links between them: the map of the
    relations asks at each of its turns (ui/layout/relations_view.py)."""
    project = QgsProject.instance() if project is None else project
    key = (frozenset(layer.id() for layer in layers), frozenset(links.between(layers, project)))
    if key not in _GUESSED:
        try:
            found = tuple(guesses(project, key[0]))
        except Exception:  # noqa: BLE001 - the map is drawn without them, and does not ask again at each turn
            logger.warning("The links between these layers were not guessed", exc_info=True)
            found = ()
        while len(_GUESSED) >= links.MOST_SETS:
            _GUESSED.pop(next(iter(_GUESSED)))
        _GUESSED[key] = found
    return _GUESSED[key]


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one (``links.forget``)."""
    _GUESSED.clear()


def offers(project: Any = None, current: str = "", limit: int = ready_duos.MOST_OFFERS, modules: Any = None,
           clock: Callable[[], float] = time.monotonic) -> List[ready_duos.Offer]:
    """The duos to offer for ``project`` (the open one by default), as « + » and the agent show them.

    Args:
        current: The id of the layer the user works on.
        modules: The panels it has; None to read them.
    """
    project = QgsProject.instance() if project is None else project
    read, layers, keys, known, sure = _guessing(project, clock)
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
    """Take back the links ``add_links`` wrote, when their panels could not be made, or when the map of the relations
    takes back the one it added."""
    project = QgsProject.instance() if project is None else project
    for name in made:
        project.relationManager().removeRelation(name)


def _filled(candidates: List[Dict[str, Any]], name: str, widgets: Sequence[Dict[str, Any]],
            words: Callable[[str], str], project: Any) -> Tuple[List[Dict[str, Any]], int]:
    """``candidates`` with the ``widgets`` in the panel ``name``, and how many of them: a widget its layer cannot have
    is left out, and those a panel has no more room for."""
    made = 0
    for widget in widgets:
        rows = next(module["rows"] for module in candidates if module["id"] == name)
        if len(model.widget_rows(rows)) >= model.MAX_ROWS:
            break  # the widgets of two panels in one: it holds no more
        args = dict(widget)
        title = args.get("title", "")
        args["title"] = ready_duos.said(title, words) if isinstance(title, tuple) else title
        if args.get("card"):
            args["card"] = words(args["card"])
        try:
            row = create_row(candidates, name, project=project, **args)
        except WidgetError as error:
            logger.info("Ready duo: a widget left out (%s)", error)
            continue
        candidates, made = model.with_row(candidates, name, row), made + 1
    return candidates, made


def panels(modules: Sequence[Dict[str, Any]], duos: Sequence[ready_duos.Duo], words: Callable[[str], str] = str,
           project: Any = None, form: str = ready_duos.DUO) -> Tuple[List[Dict[str, Any]], List[str]]:
    """``modules`` with the panels of ``duos``; then the id of the first panel of each: the upper one, or the only one.

    Args:
        form: ``DUO`` (also for a form that is none of the three), each pair opens and filters together; ``APART``,
            the same two panels, one above and one below, each chosen on its own; ``SINGLE``, their widgets in one
            panel, what is chosen first.

    Raises:
        model.ModuleError: No room for them, or no widget could be made.
    """
    project = QgsProject.instance() if project is None else project
    form = form if form in ready_duos.FORMS else ready_duos.DUO
    candidates, uppers = list(modules), []
    for duo in duos:
        kept, ids, whole = candidates, [], True
        parts = ((("bottom", (duo.above, duo.below)),) if form == ready_duos.SINGLE
                 else (("bottom", (duo.below,)), ("top", (duo.above,))))
        for place, groups in parts:
            module = model.make_module(kept, duo.named(words), place)
            module["applied_settings"] = settings(dict(module, rows=[]))
            kept = model.with_module(kept, module)
            for widgets in groups:
                kept, made = _filled(kept, module["id"], widgets, words, project)
                whole = whole and made > 0  # what chooses without what filters, or half a duo, is none
            ids.append(module["id"])
        if not whole:
            continue
        if form == ready_duos.DUO:
            kept = model.with_duo(kept, ids[1], ids[0])
        else:
            for name in ids:
                kept = model.with_duo(kept, name)  # a link left by a panel that went would make a duo of it
        candidates = kept
        uppers.append(ids[-1])
    if not uppers:
        raise model.ModuleError("None of these panels could be made from the layers as they are.")
    return candidates, uppers
