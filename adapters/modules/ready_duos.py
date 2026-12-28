# -*- coding: utf-8 -*-
"""The duos « + » and the agent offer for the open project (``core/modules/ready_duos.py``), and what makes them.

Read-only until ``add_links``: nothing of the project changes by reading it. On the main thread and bounded, as the
profile it starts from (``project_profile.read_project``).
"""
from __future__ import annotations

import dataclasses
import logging
import time
from typing import Any, Callable, Collection, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from qgis.core import QgsProject, QgsRelation

from ...core.modules import icon_choice, model, profile, ready_duos
from ...core.modules.apply_plan import settings
from ...core.modules.duos import FILTERING
from ...core.modules.errors import WidgetError
from ...core.modules.facets import Link
from . import links
from . import project_profile
from .project_profile import READ_MAX_AGE, read_project
from .rows import create_row
from .store import read_modules, retired

logger = logging.getLogger("FilterMate.Modules")

BUDGET = 1.5  # seconds of the main thread for the keys and the values of the links guessed, after the profile
MOST_VALUES = 100000  # the values of a key compared with those of a field that looks like it
OPENED = 0.5  # the same, and for the profile, when the map of the relations reads layers: the tab opens at once
RETRY = 10.0  # seconds the map is drawn without the guesses of layers that failed, before they are read again
# {the state of the layers asked (``_state``, and what their forms and joins say): (the links guessed between them, until
# when for those that failed, or None)}: their values are read once
_GUESSED: Dict[FrozenSet[Tuple[Any, ...]], Tuple[Tuple[Link, ...], Optional[float]]] = {}
_GUESSED_AT: Dict[Any, float] = {}  # when each was read: not kept past READ_MAX_AGE
_ERA = 0  # how many times the project was forgotten: ``era``


def _style_field(layer: Any) -> str:
    """The field the layer is coloured by on the map; "" for none, or an expression."""
    renderer = layer.renderer()
    name = renderer.classAttribute() if hasattr(renderer, "classAttribute") else ""
    index = layer.fields().lookupField(name.strip('"')) if name else -1
    return layer.fields().at(index).name() if index >= 0 else ""


def _hints(layer: Any, form: str = "") -> ready_duos.Hints:
    """``form``: the field the forms of the other layers name its features by (``links.labels``)."""
    try:
        return ready_duos.Hints(_style_field(layer), layer.displayField() or "", form)
    except (AttributeError, RuntimeError):
        return ready_duos.Hints(form=form)


# What describe_layer says with the fields of a filtered layer (``layer_told``): they are those the filter left
OF_THE_FILTERED = "read from the features the filter of the layer keeps"
# A table of a server can change without QGIS knowing: its reading is kept a while (``project_profile.READ_MAX_AGE``)
MAY_BE_LATE = "values changed outside QGIS in the last 5 minutes may be missing"
_DATABASES = ("postgres", "spatialite", "mssql", "oracle", "hana")


def layer_told(layer: Any, project: Any = None, **reading: Any) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """What describe_layer tells of the fields of a vector layer, from one reading of it (``project_profile``, kept
    until the layer changes): ``{field: its flaw}`` and ``ready_duos.fits``; ({}, {}) for another layer.

    The fields worth a widget are told of a layer whose values were all read, and of no other (review of
    26/12/2026): a web service, a layer too big or one the time ran out on would be told to have neither a category
    nor a number, and a panel takes no row of a web service. Of a filtered layer they come with ``OF_THE_FILTERED``
    under ``read``: a field of one value there may hold ten without the filter."""
    from .project_profile import _read_layer
    read, whole = _read_layer(layer, project, **reading)  # ``reading``: its budget and its clock, for the tests
    if read is None:
        return {}, {}
    fits = ready_duos.fits(read, _hints(layer, links.labels(project).get(read.layer_id, ""))) if whole else {}
    if fits and read.filtered:
        fits["read"] = OF_THE_FILTERED
    flaws = profile.flaws(read)  # the fields to avoid come from the same reading
    if (fits or flaws) and _provider(layer) in _DATABASES:
        fits["read"] = "; ".join(filter(None, (fits.get("read"), MAY_BE_LATE)))
    return flaws, fits


def _provider(layer: Any) -> str:
    provider = getattr(layer, "providerType", None)
    return provider() if provider is not None else ""


def layer_fits(layer: Any, project: Any = None) -> Dict[str, Any]:
    """The fields of a vector layer worth a widget (``layer_told``); {} for another layer, or one not read whole."""
    return layer_told(layer, project)[1]


def _keys(layers: Sequence[Any], deadline: float, clock: Callable[[], float],
          most: Optional[int] = None) -> Dict[str, str]:
    """``{layer: its unique key field}``; a key to prove by reading the layer is left out once the time is up, and for
    a layer of more than ``most`` features (None: whatever its size)."""
    from ..qgis.source_capability_probe import feature_count_or_none, stable_key_for_layer
    found = {}
    for layer in layers:
        try:
            small = most is None or 0 < (feature_count_or_none(layer) or -1) <= most  # None: a count not known
            key = stable_key_for_layer(layer, scan=small and clock() < deadline)
        except RuntimeError:  # deleted meanwhile
            continue
        if key.is_field:
            found[layer.id()] = key.name
    return found


def _filtered(layer: Any) -> bool:
    """Whether ``layer`` shows some of its features only: its values are those its filter leaves, not its own."""
    return bool((layer.subsetString() or "").strip())


def _readable(layer: Any) -> bool:
    """Whether the map of the relations reads the values of ``layer`` to guess its links: without a filter (a link would
    come and go with it, or be false: a field unique in what a filter leaves), not read through a network, of at most
    ``MOST_VALUES`` features (read when the tab opens, on the main thread)."""
    from ..qgis.source_capability_probe import capability_for_layer, feature_count_or_none
    capability = capability_for_layer(layer)
    count = feature_count_or_none(layer)
    return (not _filtered(layer) and not (capability is not None and capability.is_remote)
            and isinstance(count, int) and 0 < count <= MOST_VALUES)


def _state(layer: Any) -> Tuple[Any, ...]:
    """What the links guessed for ``layer`` depend on that is read at each turn of the map without reading its
    features: its filter, its source, its fields, how many features it has. A value edited that changes none of them
    is seen when a guess is confirmed (``still_holds``)."""
    from ..qgis.source_capability_probe import feature_count_or_none
    return (layer.id(), layer.subsetString() or "", layer.source(), feature_count_or_none(layer),
            tuple((field.name(), field.typeName()) for field in layer.fields()))


def _holds(link: Link, project: QgsProject) -> bool:
    """Whether every value of the child is one of the parent: what their names say, checked."""
    parent, child = project.mapLayer(link.parent), project.mapLayer(link.child)
    values = []
    for layer, name in ((child, link.child_field), (parent, link.parent_field)):
        index = layer.fields().lookupField(name) if layer is not None else -1
        if index < 0 or not 0 <= layer.featureCount() <= MOST_VALUES:  # -1: a count the provider does not know
            return False
        found = layer.uniqueValues(index, MOST_VALUES + 1)
        if len(found) > MOST_VALUES:  # PostgreSQL guessed fewer features than there are
            return False
        values.append({str(value) for value in found if value is not None and str(value) != "NULL"})
    return len(values[0]) > 1 and values[0] <= values[1]


def _proven(link: Link, project: QgsProject) -> bool:
    """Whether the values of its two layers prove ``link``, whatever says it: its layers as the map reads them
    (``_readable``), each value of the field of the parent once, every value of the child one of them, two at least."""
    from ..qgis.feature_count import count_up_to

    def read(layer_id: str, name: str) -> Optional[Tuple[Any, List[Any]]]:
        layer = project.mapLayer(layer_id)
        index = layer.fields().lookupField(name) if layer is not None and _readable(layer) else -1
        return (layer, list(layer.uniqueValues(index, MOST_VALUES + 1))) if index >= 0 else None

    def known(values: Sequence[Any]) -> Set[str]:
        return {str(value) for value in values if value is not None and str(value) != "NULL"}
    parent, child = read(link.parent, link.parent_field), read(link.child, link.child_field)
    if parent is None or child is None:
        return False
    (layer, keys), values = parent, known(child[1])
    return (max(len(keys), len(child[1])) <= MOST_VALUES  # past it, they were not read to their end
            and len(known(keys)) == len(keys) and len(values) > 1 and values <= known(keys)
            and count_up_to(layer, MOST_VALUES, exact=True) == len(keys))


def _said(layers: Sequence[Any], known: Sequence[Link], project: QgsProject, late: Callable[[], bool]) -> Dict[Link, str]:
    """The links the forms and the joins of ``layers`` say (``links.stated``) that their values prove, and which of the
    two says each, until it is ``late``: one at most between two layers, the first that holds, and none between two
    that one of ``known`` joins. A join is tried both ways: the parent is the layer that has each value once, the one
    joined when both do."""
    joined, found = {frozenset((link.parent, link.child)) for link in known}, {}
    for said, origin in links.stated(layers, project).items():
        pair = frozenset((said.parent, said.child))
        for link in (said, links.reverse(said)) if origin == links.JOIN else (said,):
            if pair in joined:
                break
            if late():
                return found
            try:
                if _proven(link, project):
                    found[link] = origin
                    joined.add(pair)
            except (RuntimeError, SystemError, TypeError):  # a layer deleted meanwhile, a field of maps or lists
                continue
    return found


def _guessing(project: QgsProject, clock: Callable[[], float], only: Optional[Collection[str]] = None,
              budget: float = BUDGET, linked: bool = True, most: Optional[int] = None
              ) -> Tuple[Any, List[Any], Dict[str, str], List[Link], List[Link], Dict[Link, str]]:
    """(the profile of ``project``, its layers, their keys, the links between them, the links to propose between them,
    checked on their values, those of them a form or a join says (``_said``)); of the layers ``only`` names when given.
    What a form or a join says comes first: what is guessed is proposed only between two layers it proves nothing of.
    A layer filtered has none: its values are those its filter leaves.

    Args:
        budget: The seconds of the profile, then as many for the keys and the values of the links guessed.
        linked: False to guess a link between two layers a link joins too: what is guessed does not change with them.
        most: The most features of a layer whose key is proved by reading it; None for any.
    """
    read = read_project(project, budget=budget, only=only)
    layers = [layer for layer in (project.mapLayer(own.layer_id) for own in read.layers) if layer is not None]
    deadline = clock() + budget
    local = {own.layer_id for own in read.layers if not own.remote}
    keys = {own.layer_id: own.key for own in read.layers if own.key}
    keys.update(_keys([layer for layer in layers if layer.id() in local and layer.id() not in keys], deadline, clock,
                      most))
    known = links.between(layers, project)
    filtered = {layer.id() for layer in layers if _filtered(layer)}
    whole = [own for own in read.layers if not own.remote and not own.protected and own.layer_id not in filtered]
    # « Codes_fid », that a join with « Codes » brings, holds its keys whatever the two layers have in common
    brought = {layer.id(): links.brought(layer) for layer in layers}
    whole = [dataclasses.replace(own, fields=tuple(field for field in own.fields if field.name not in
                                                   brought[own.layer_id])) if brought.get(own.layer_id) else own
             for own in whole]
    shown = {own.layer_id for own in whole}
    said = _said([layer for layer in layers if layer.id() in shown], known if linked else (), project,
                 lambda: clock() > deadline)
    sure, named = ready_duos.guessed(whole, [*known, *said] if linked else list(said), keys)
    sure = [*said, *sure]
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
    return read, layers, keys, known, sure, said


def guesses(project: Any = None, layers: Optional[Collection[str]] = None,
            clock: Callable[[], float] = time.monotonic) -> List[Link]:
    """The links two layers of ``project`` (the open one by default) have by what a form or a join says of them, else by
    the names and the values of their fields, that neither the project nor their database declares: never followed
    until the user confirms one (« + », the map of the relations). Their values prove each; one at most between two
    layers; none with a layer filtered.

    Args:
        layers: The ids of the layers to guess between; None for those of the project (``project_profile``).
    """
    project = QgsProject.instance() if project is None else project
    return _guessing(project, clock, layers)[4]


def guessed_between(layers: Sequence[Any], project: Any = None,
                    clock: Callable[[], float] = time.monotonic) -> Tuple[Link, ...]:
    """``guesses`` between ``layers`` for the map of the relations (ui/layout/relations_view.py), which asks at each of
    its turns: read again only when one of them changes (``_state``: its filter, source, fields or count), or what
    their forms and their joins say.

    Only the layers it can read at once are read (``_readable``): one filtered, too big or behind a network is
    guessed again once it can be. A link is guessed between two layers whether a link already joins them or not (the
    map leaves those out): adding or taking back a relation reads nothing again. Layers whose guesses failed are drawn
    without them for ``RETRY`` seconds.
    """
    project = QgsProject.instance() if project is None else project
    key = frozenset((*(_state(layer) for layer in layers), *links.stated(layers, project).items()))
    if key in _GUESSED and (clock() - _GUESSED_AT.get(key, clock()) <= READ_MAX_AGE if _GUESSED[key][1] is None
                            else clock() < _GUESSED[key][1]):
        return _GUESSED[key][0]
    found: Tuple[Link, ...] = ()
    until: Optional[float] = None
    asked = [layer.id() for layer in layers if _readable(layer)]
    if len(asked) > 1:
        try:
            found = tuple(_guessing(project, clock, asked, OPENED, linked=False, most=profile.MAX_ZONE_FEATURES)[4])
        except Exception:  # noqa: BLE001 - the map is drawn without them, and asks again a while later
            logger.warning("The links between these layers were not guessed", exc_info=True)
            until = clock() + RETRY
    _GUESSED.pop(key, None)
    while len(_GUESSED) >= links.MOST_SETS:
        _GUESSED.pop(next(iter(_GUESSED)))
    _GUESSED[key] = (found, until)
    _GUESSED_AT[key] = clock()
    return found


def next_retry(clock: Callable[[], float] = time.monotonic) -> Optional[float]:
    """Seconds until the guesses that failed are read again (``guessed_between``); None when none waits. The map of
    the relations reads itself again then: nothing else would tell it."""
    pending = [until for _found, until in _GUESSED.values() if until is not None]
    return max(0.0, min(pending) - clock()) if pending else None


def still_holds(link: Link, project: Any = None) -> bool:
    """Whether ``link`` holds on the values its two layers have now, read again (``_proven``): what ``guessed_between``
    keeps may be older than an edit. False reads them again at the next turn of the map."""
    project = QgsProject.instance() if project is None else project
    try:
        held = _proven(link, project)
    except RuntimeError:  # deleted meanwhile
        held = False
    if not held:
        for key in [key for key in _GUESSED if any(state[0] in (link.parent, link.child) for state in key)]:
            del _GUESSED[key]
    return held


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one (``links.forget``), and what the
    map of the relations added to the last one is not taken back from this one (``era``)."""
    global _ERA
    _GUESSED.clear()
    project_profile.forget()
    _ERA += 1


def era() -> int:
    """How many times the project was forgotten (``forget``, at each project cleared or read)."""
    return _ERA


def offers(project: Any = None, current: str = "", limit: int = ready_duos.MOST_OFFERS, modules: Any = None,
           clock: Callable[[], float] = time.monotonic) -> List[ready_duos.Offer]:
    """The duos to offer for ``project`` (the open one by default), as « + » and the agent show them.

    Args:
        current: The id of the layer the user works on.
        modules: The panels it has; None to read them.
    """
    project = QgsProject.instance() if project is None else project
    read, layers, keys, known, sure, said = _guessing(project, clock)
    labels = links.labels(project)
    return ready_duos.offers(read, known, {layer.id(): _hints(layer, labels.get(layer.id(), "")) for layer in layers}, keys,
                             read_modules(project) if modules is None else modules, current, limit, guesses=sure,
                             stated=said)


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


def still_added(link: Link, made: Sequence[str], project: Any = None) -> bool:
    """Whether the relations ``add_links`` wrote for ``link`` (their ids ``made``) are in the project as it wrote them:
    one the user changed or wrote again meanwhile is the user's, never taken back."""
    project = QgsProject.instance() if project is None else project
    manager = project.relationManager()
    for name in made:
        relation = manager.relation(name)
        if not relation.isValid() or (relation.referencedLayerId(), relation.referencingLayerId(),
                                      dict(relation.fieldPairs())) != (link.parent, link.child,
                                                                       {link.child_field: link.parent_field}):
            return False
    return bool(made)


def _filled(candidates: List[Dict[str, Any]], name: str, widgets: Sequence[Dict[str, Any]],
            words: Callable[[str], str], project: Any) -> Tuple[List[Dict[str, Any]], int]:
    """``candidates`` with the ``widgets`` in the panel ``name``, and how many of them: a widget its layer cannot have
    is left out, and those a panel has no more room for. None without its spatial filter: the counts of the layers
    around a choice would count them whole."""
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
            if widget.get("kind") == "spatial":
                return candidates, 0
            continue
        candidates, made = model.with_row(candidates, name, row), made + 1
    return candidates, made


def native_settings(duos: Sequence[ready_duos.Duo], made: Sequence[Dict[str, Any]],
                    project: Any = None) -> List[Dict[str, Any]]:
    """What FILTERING is set to under the panels of ``duos`` made ``ABOVE``, as ``panel_options.set_layer_options``
    takes it: for the layer chosen in each upper panel, the relation and the distance its lower panel would have
    filtered by, and its layers to filter when it names some: a duo around a layer names none since 20/12/2026
    (« Celles que je coche »), and those of FILTERING stay as the user has them. The first duo of a layer says it; a
    duo FILTERING cannot stand for says nothing.

    Args:
        made: The panels ``panels`` made of them: a duo it left out (no widget its layer could have) has no panel
            above FILTERING, and the options of its layer stay as the user has them. A layer to filter the project
            no longer has is left out, and with none left nothing is set.
    """
    project = QgsProject.instance() if project is None else project
    read = {row.get("layer_id") for module in made if module.get("duo") == FILTERING
            for row in model.widget_rows(module["rows"])}
    found: Dict[str, Dict[str, Any]] = {}
    for duo in duos:
        native = ready_duos.native_filter(duo)
        if native is None or native["layer"] not in read:
            continue
        targets = [layer_id for layer_id in native["targets"] if project.mapLayer(layer_id) is not None]
        if targets or not native["targets"]:
            found.setdefault(native["layer"], dict(native, targets=targets))
    # A duo that names no layer to filter leaves those of FILTERING as the user has them: they tick their own
    return [dict(layer=layer, filtering=dict(dict(layers_to_filter=native["targets"]) if native["targets"] else {},
                                             geometric_predicates=native["predicates"],
                                             buffer_value=native["metres"]))
            for layer, native in found.items()]


def panels(modules: Sequence[Dict[str, Any]], duos: Sequence[ready_duos.Duo], words: Callable[[str], str] = str,
           project: Any = None, form: str = ready_duos.DUO) -> Tuple[List[Dict[str, Any]], List[str]]:
    """``modules`` with the panels of ``duos``; then the id of the first panel of each: the upper one, or the only one.

    Args:
        form: ``DUO`` (also for a form that is none of them), each pair opens and filters together; ``APART``,
            the same two panels, one above and one below, each chosen on its own; ``SINGLE``, their widgets in one
            panel, what is chosen first; ``DASHBOARD``, the same single panels, which the caller then puts on the page of
            the panels window (nothing here knows a window); ``ABOVE``, the upper panel alone, which opens with FILTERING
            (``native_settings`` says what FILTERING is then set to): a duo FILTERING cannot stand for is made a duo.

    Raises:
        model.ModuleError: No room for them, or no widget could be made.
    """
    project = QgsProject.instance() if project is None else project
    form = form if form in ready_duos.FORMS else ready_duos.DUO
    candidates, uppers = list(modules), []
    for duo in duos:
        kept, ids, whole = candidates, [], True
        above = form == ready_duos.ABOVE and ready_duos.native_filter(duo) is not None
        parts = ((("bottom", (duo.above, duo.below)),) if form in (ready_duos.SINGLE, ready_duos.DASHBOARD)
                 else (("top", (duo.above,)),) if above
                 else (("bottom", (duo.below,)), ("top", (duo.above,))))
        for place, groups in parts:
            module = model.make_module(kept, duo.named(words), place, retired=retired())
            module["applied_settings"] = settings(dict(module, rows=[]))
            kept = model.with_module(kept, module)
            for widgets in groups:
                kept, made = _filled(kept, module["id"], widgets, words, project)
                whole = whole and made > 0  # what chooses without what filters, or half a duo, is none
            # The icon of its subject, as a panel the agent makes (core/modules/icon_choice.py, 22/12/2026), unless a
            # tab beside it has it: a pair is one tab, with the icon of its panel above (audit of 23/12/2026, B1)
            filled = next(tab for tab in kept if tab["id"] == module["id"])
            paired = len(parts) == 2 and form != ready_duos.APART
            taken = () if paired and place == "bottom" else icon_choice.siblings(
                kept, module["id"], ids[0] if paired else "")
            icon = icon_choice.panel_icon(filled, filled["icon"], taken)
            if icon != filled["icon"]:
                kept = model.changed_module(kept, module["id"], icon=icon)
            ids.append(module["id"])
        if not whole:
            continue
        if above:
            kept = model.with_duo(kept, ids[0], FILTERING)
        elif form in (ready_duos.DUO, ready_duos.ABOVE):
            kept = model.with_duo(kept, ids[1], ids[0])
        else:
            for name in ids:
                kept = model.with_duo(kept, name)  # a link left by a panel that went would make a duo of it
        candidates = kept
        uppers.append(ids[-1])
    if not uppers:
        raise model.ModuleError("None of these panels could be made from the layers as they are.")
    return candidates, uppers
