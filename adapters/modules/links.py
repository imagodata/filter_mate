# -*- coding: utf-8 -*-
"""The links between the layers of the project that the panels follow: the relations the project declares, and the
foreign keys their database declares.

What the forms (« Value relation ») and the joins of the layers say (``stated``) is never followed by itself, nor a link
only guessed from the names of two fields (``core/modules/profile``): both are proposed (``ready_duos.guesses``). A form
lists the features by a field that may repeat, a join takes the first row it finds, and neither says so: followed as a
relation, they kept the wrong features, and changed what the panels of a project keep without a word (review of
28/12/2026).
"""
from __future__ import annotations

from collections import Counter
import logging
from typing import Callable, Collection, Dict, FrozenSet, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Tuple

from qgis.core import QgsProject, QgsRelationManager, QgsVectorLayer

from ...core.modules.facets import Link

logger = logging.getLogger("FilterMate.Modules")

# What says a link (``origins``, ``told``), the first ones first; the panels follow the first two
RELATION, DATABASE, FORM, JOIN = "relation", "database", "form", "join"
FOLLOWED = (RELATION, DATABASE)
# {the ids of the layers asked: the links their databases declare}: the catalogue of a server is asked once. Not their
# sources: that of PostgreSQL holds the filter, which changes at each click.
_FOUND: Dict[FrozenSet[str], Tuple[Link, ...]] = {}
MOST_SETS = 30
_KEYS: Dict[Link, None] = {}  # every link found there since the project opened: what ``told`` says of the databases
# QgsFields.FieldOrigin, the same numbers from 3.28 to 4.4: a field the source holds, the only one a filter can name, and
# one a join brings
_PROVIDER_ORIGIN, _JOIN_ORIGIN = 1, 2


def _link(relation) -> List[Link]:
    """The link of a relation of one pair of fields. A key of several fields is followed by none of them alone; a
    relation made for a polymorphic one only holds for some of its features, and a date is not written as a key."""
    if not relation.isValid() or getattr(relation, "polymorphicRelationId", str)():
        return []
    pairs = relation.fieldPairs()
    if len(pairs) != 1:
        return []
    (child, parent), = pairs.items()
    for layer, name in ((relation.referencedLayer(), parent), (relation.referencingLayer(), child)):
        index = layer.fields().lookupField(name)
        if index < 0 or layer.fields().at(index).isDateOrTime():
            return []
    return [Link(relation.referencedLayerId(), parent, relation.referencingLayerId(), child)]


def declared(project=None) -> List[Link]:
    """The relations of the project (its properties, « Relations »)."""
    project = QgsProject.instance() if project is None else project
    return [link for _name, relation in sorted(project.relationManager().relations().items())
            for link in _link(relation)]


def _of_database(layers: List[QgsVectorLayer]) -> Tuple[Link, ...]:
    """The foreign keys between ``layers`` (PostgreSQL, GeoPackage)."""
    key = frozenset(layer.id() for layer in layers)
    if key not in _FOUND:
        try:
            found = [link for relation in QgsRelationManager.discoverRelations([], layers) for link in _link(relation)]
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("The links of the database were not read", exc_info=True)
            found = []
        while len(_FOUND) >= MOST_SETS:
            _FOUND.pop(next(iter(_FOUND)))
        _FOUND[key] = tuple(found)
        _KEYS.update(dict.fromkeys(found))
    return _FOUND[key]


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one."""
    _FOUND.clear()
    _KEYS.clear()


def _followed(names: Collection[str], project: Optional[QgsProject], keys: Iterable[Link]) -> Dict[Link, str]:
    """The relations of ``project``, then the ``keys`` of its databases, between the layers ``names``, and which of the
    two says each."""
    found: Dict[Link, str] = {}
    for origin, links in ((RELATION, declared(project)), (DATABASE, keys)):
        for link in links:
            if link.parent in names and link.child in names:
                found.setdefault(link, origin)
    return found


def origins(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """The links ``between`` ``layers``, in its order, and what says each: ``RELATION`` a relation of the project,
    ``DATABASE`` a foreign key."""
    layers = list(layers)
    names = {layer.id() for layer in layers}
    return _followed(names, project, _of_database(layers)) if len(names) > 1 else {}


def between(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> List[Link]:
    """The links between ``layers``, each once, those of the project first."""
    return list(origins(layers, project))


# --- what the forms and the joins say, to propose -------------------------------------------------------------------


class _Form(NamedTuple):
    """A field shown as « Value relation »: it holds the ``key`` of a feature of a layer, named by ``value``."""

    field: str
    layer_id: str
    layer_name: str  # what QGIS finds the layer by when its id is gone: added again, a style of another project
    key: str
    value: str
    several: bool  # it holds a list of keys


def _forms(layer: QgsVectorLayer) -> Iterator[_Form]:
    """The fields of ``layer`` whose form chooses a feature of another one, read at each call: a form changes without
    a word of the project."""
    from ...infrastructure.utils.layer_utils import value_relation_target
    for field in layer.fields():
        setup = field.editorWidgetSetup()
        if setup.type() != "ValueRelation":
            continue
        config = setup.config()
        # As texts: a project of an older QGIS keeps yes and no so. The form keeps NULL for a key left empty.
        said = [str(part or "").strip() for part in (*value_relation_target(config), config.get("Key"),
                                                     config.get("Value"), config.get("AllowMulti"))]
        layer_id, layer_name, key, value, several = ("" if text == "NULL" else text for text in said)
        yield _Form(field.name(), layer_id, layer_name, key, value, several.casefold() not in ("", "0", "false"))


def _holder(form: _Form, project: QgsProject) -> str:
    """The id of the layer ``form`` chooses in, found by its name when its id is gone; "" when two layers bear that
    name: nothing says which."""
    if not form.layer_name or project.mapLayer(form.layer_id) is not None:
        return form.layer_id
    named = project.mapLayersByName(form.layer_name)
    return named[0].id() if len(named) == 1 else ""


def labels(project: Optional[QgsProject] = None) -> Dict[str, str]:
    """``{layer: the field the forms of ``project`` name its features by}`` (their ``Value``), the one most of them
    choose; none for a form that shows the key itself, which names nothing."""
    project = QgsProject.instance() if project is None else project
    said: Dict[str, Counter] = {}
    for layer in project.mapLayers().values():
        if isinstance(layer, QgsVectorLayer):
            for form in _forms(layer):
                if form.value not in ("", form.key):
                    said.setdefault(_holder(form, project), Counter())[form.value] += 1
    return {layer_id: min(counts, key=lambda name: (-counts[name], name)) for layer_id, counts in said.items()}


def _origin(fields, index: int) -> int:
    origin = fields.fieldOrigin(index)
    return int(getattr(origin, "value", origin))


def brought(layer: QgsVectorLayer) -> FrozenSet[str]:
    """The fields a join of ``layer`` brings: their values are those of the layer joined, and prove no link with it."""
    fields = layer.fields()
    return frozenset(field.name() for index, field in enumerate(fields) if _origin(fields, index) == _JOIN_ORIGIN)


def _held(layer: QgsVectorLayer, name: str) -> bool:
    """Whether ``layer`` has a field named exactly ``name`` that a link can be followed through: not an expression, a
    field its source does not hold (its filter could not name it), a date, which is not written as a key. By its name
    alone: ``lookupField`` would take the alias of another one."""
    fields = layer.fields()
    index = fields.indexFromName(name)
    return index >= 0 and _origin(fields, index) == _PROVIDER_ORIGIN and not fields.at(index).isDateOrTime()


def _of_forms(layer: QgsVectorLayer, layers: Mapping[str, QgsVectorLayer], project: QgsProject) -> List[Link]:
    """What the forms of ``layer`` say; not a field that holds several keys."""
    found = []
    for form in _forms(layer):
        name = _holder(form, project)
        parent = layers.get(name)
        if parent is not None and parent is not layer and not form.several and _held(layer, form.field) and _held(
                parent, form.key):
            found.append(Link(name, form.key, layer.id(), form.field))
    return found


def _of_joins(layer: QgsVectorLayer, layers: Mapping[str, QgsVectorLayer], _project: QgsProject) -> List[Link]:
    """What the joins of ``layer`` say: its field holds the key of the layer joined."""
    found = []
    for join in layer.vectorJoins():
        parent = layers.get(join.joinLayerId())  # none for the hidden layer of the labels moved by hand
        if parent is not None and parent is not layer and _held(parent, join.joinFieldName()) and _held(
                layer, join.targetFieldName()):
            found.append(Link(join.joinLayerId(), join.joinFieldName(), layer.id(), join.targetFieldName()))
    return found


def reverse(link: Link) -> Link:
    """The same two fields, the other layer holding the key."""
    return Link(link.child, link.child_field, link.parent, link.parent_field)


def stated(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """The links the forms and the joins of ``layers`` say between them, those of the forms first, and which of the two
    says each (``FORM``, ``JOIN``). Not followed (``between``), nor proven: no value is read here.

    A form says which side holds the key. A join does not: QGIS takes the first row that has the value, so the layer
    joined may have several (a year each) for one feature. It is taken for the parent here, as its author wrote it;
    ``ready_duos`` tries both ways on the values, this one first, which it keeps for a join of one to one."""
    project = QgsProject.instance() if project is None else project
    names = {layer.id(): layer for layer in layers}
    found: Dict[Link, str] = {}
    readers: Tuple[Tuple[str, Callable[..., List[Link]]], ...] = ((FORM, _of_forms), (JOIN, _of_joins))
    for origin, read in readers:
        for _layer_id, layer in sorted(names.items()):
            try:
                links = read(layer, names, project)
            except (AttributeError, RuntimeError, TypeError):  # deleted meanwhile
                logger.debug("The links a layer says were not read", exc_info=True)
                continue
            for link in links:
                found.setdefault(link, origin)
    return found


# --- what the agent is told -----------------------------------------------------------------------------------------


def told(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """The links between ``layers`` the agent is told of, and what says each: those the panels follow (``FOLLOWED``),
    then what a form or a join says of two layers none of them joins. The same two fields said both ways (a form and
    the join the other way round, two layers joined to each other) are one link, that of the form. No panel follows a
    layer linked to itself: it is not told. Which side of a ``JOIN`` holds the key is not known (``stated``).

    Read at each request, on the main thread: no value of a layer, and no request to a database. A foreign key is told
    once the panels, « + » or the map of the relations have found it (``between``): each layer added or taken away,
    which the agent does often, would ask the catalogue of the server again."""
    names = {layer.id(): layer for layer in layers}
    found = _followed(names, project, list(_KEYS))
    found = {link: origin for link, origin in found.items() if link.parent != link.child}
    joined = {frozenset((link.parent, link.child)) for link in found}
    for link, origin in stated(names.values(), project).items():
        if frozenset((link.parent, link.child)) not in joined and reverse(link) not in found:
            found[link] = origin
    return found


def around(layer: QgsVectorLayer, project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """``told`` of ``layer`` and the other layers of ``project``: its own links."""
    project = QgsProject.instance() if project is None else project
    others = [other for other in project.mapLayers().values()
              if isinstance(other, QgsVectorLayer) and other.isValid() and other.id() != layer.id()]
    return {link: origin for link, origin in told([layer, *others], project).items()
            if layer.id() in (link.parent, link.child)}
