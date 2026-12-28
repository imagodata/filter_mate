# -*- coding: utf-8 -*-
"""The links between the layers of the project that the panels follow: the relations the project declares, the foreign
keys their database declares, then what the forms (« Value relation ») and the joins of the layers say.

A link only guessed from the names of two fields is never followed by itself: it is proposed (``core/modules/profile``).
"""
from __future__ import annotations

from collections import Counter
import logging
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Tuple

from qgis.core import QgsProject, QgsRelationManager, QgsVectorLayer

from ...core.modules.facets import Link

logger = logging.getLogger("FilterMate.Modules")

Pair = FrozenSet[str]  # two layers, whichever holds the key of the other

# What says a link (``origins``), the first ones first
RELATION, DATABASE, FORM, JOIN = "relation", "database", "form", "join"
# {the ids of the layers asked: the links their databases declare, the layers their keys join}: the catalogue of a
# server is asked once. Not their sources: that of PostgreSQL holds the filter, which changes at each click.
_FOUND: Dict[FrozenSet[str], Tuple[Tuple[Link, ...], FrozenSet[Pair]]] = {}
MOST_SETS = 30
MOST_ASKED = 40  # the layers whose databases are asked for the links of one (``around``)
# QgsFields.FieldOrigin of a field the source holds, the same number from 3.28 to 4.4: the only one a filter can name
_PROVIDER_ORIGIN = 1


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


def _joined(relations: Iterable[Any]) -> FrozenSet[Pair]:
    """The layers ``relations`` join two by two, by a key no panel follows too (``_link``)."""
    return frozenset(frozenset((relation.referencedLayerId(), relation.referencingLayerId()))
                     for relation in relations if relation.isValid())


def _of_database(layers: List[QgsVectorLayer]) -> Tuple[Tuple[Link, ...], FrozenSet[Pair]]:
    """The foreign keys between ``layers`` (PostgreSQL, GeoPackage), and the layers they join."""
    key = frozenset(layer.id() for layer in layers)
    if key not in _FOUND:
        try:
            relations = QgsRelationManager.discoverRelations([], layers)
            found = tuple(link for relation in relations for link in _link(relation)), _joined(relations)
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("The links of the database were not read", exc_info=True)
            found = (), frozenset()
        while len(_FOUND) >= MOST_SETS:
            _FOUND.pop(next(iter(_FOUND)))
        _FOUND[key] = found
    return _FOUND[key]


class _Form(NamedTuple):
    """A field shown as « Value relation »: it holds the ``key`` of a feature of ``layer_id``, named by ``value``."""

    field: str
    layer_id: str
    key: str
    value: str
    several: bool  # it holds a list of keys
    among: str  # the expression that says which features it chooses among; "" for all of them


def _forms(layer: QgsVectorLayer) -> Iterator[_Form]:
    """The fields of ``layer`` whose form chooses a feature of another one, read at each call: a form changes without
    a word of the project."""
    for field in layer.fields():
        setup = field.editorWidgetSetup()
        if setup.type() != "ValueRelation":
            continue
        config = setup.config()
        # As texts: a project of an older QGIS keeps yes and no so. The form keeps NULL for a key left empty.
        said = [str(config.get(name) or "").strip()
                for name in ("Layer", "Key", "Value", "AllowMulti", "FilterExpression")]
        layer_id, key, value, several, among = ("" if text == "NULL" else text for text in said)
        yield _Form(field.name(), layer_id, key, value, several.casefold() not in ("", "0", "false"), among)


def labels(project: Optional[QgsProject] = None) -> Dict[str, str]:
    """``{layer: the field the forms of ``project`` name its features by}`` (their ``Value``), the one most of them
    choose; none for a form that shows the key itself, which names nothing."""
    project = QgsProject.instance() if project is None else project
    said: Dict[str, Counter] = {}
    for layer in project.mapLayers().values():
        if isinstance(layer, QgsVectorLayer):
            for form in _forms(layer):
                if form.value not in ("", form.key):
                    said.setdefault(form.layer_id, Counter())[form.value] += 1
    return {layer_id: min(counts, key=lambda name: (-counts[name], name)) for layer_id, counts in said.items()}


def _followed(layer: QgsVectorLayer, name: str) -> int:
    """The index of the field of ``layer`` named exactly ``name``, when a link can be followed through it; else -1: an
    expression, a field its source does not hold (its filter could not name it), a date, which is not written as a
    key. By its name alone: ``lookupField`` would take the alias of another one."""
    fields = layer.fields()
    index = fields.indexFromName(name)
    if index < 0:
        return -1
    origin = fields.fieldOrigin(index)
    held = int(getattr(origin, "value", origin)) == _PROVIDER_ORIGIN
    return index if held and not fields.at(index).isDateOrTime() else -1


def _of_forms(layer: QgsVectorLayer, layers: Mapping[str, QgsVectorLayer]) -> List[Link]:
    """What the forms of ``layer`` say. Not a field that holds several keys, nor one that chooses among some features
    of the other layer: one table often holds every list of values, « 1 » is the code of a state and of a material,
    and only the filter of the form tells them apart. But when that key is the primary one, each value names one
    feature, whatever the form chooses among."""
    found = []
    for form in _forms(layer):
        parent = layers.get(form.layer_id)
        if parent is None or parent is layer or form.several or _followed(layer, form.field) < 0:
            continue
        key = _followed(parent, form.key)
        if key >= 0 and (not form.among or list(parent.primaryKeyAttributes()) == [key]):
            found.append(Link(form.layer_id, form.key, layer.id(), form.field))
    return found


def _of_joins(layer: QgsVectorLayer, layers: Mapping[str, QgsVectorLayer]) -> List[Link]:
    """What the joins of ``layer`` say: its field holds the key of the layer joined."""
    found = []
    for join in layer.vectorJoins():
        parent = layers.get(join.joinLayerId())  # none for the hidden layer of the labels moved by hand
        if parent is not None and parent is not layer and _followed(parent, join.joinFieldName()) >= 0 and _followed(
                layer, join.targetFieldName()) >= 0:
            found.append(Link(join.joinLayerId(), join.joinFieldName(), layer.id(), join.targetFieldName()))
    return found


def _stated(layers: Mapping[str, QgsVectorLayer], known: FrozenSet[Pair]) -> Dict[Link, str]:
    """The links the forms and the joins of ``layers`` say, those of the forms first, and which of the two says each.

    Only between two layers no relation nor key of a database joins (``known``): the links of the same two layers are
    one (``core/modules/facets.py``: a cable of the structure it starts from or ends at), so one more there would
    change what the panels of a project keep today. And only when they all go one way: a town chosen in its district
    and the main town of each district ask two questions, and no one said which the panels follow. The same two fields
    said from both sides are one link, the first one: that of a form, else of the first layer by its id."""
    found: Dict[Link, str] = {}
    readers: Tuple[Tuple[str, Callable[..., List[Link]]], ...] = ((FORM, _of_forms), (JOIN, _of_joins))
    for origin, read in readers:
        for _layer_id, layer in sorted(layers.items()):
            try:
                links = read(layer, layers)
            except (AttributeError, RuntimeError, TypeError):  # deleted meanwhile
                logger.debug("The links a layer says were not read", exc_info=True)
                continue
            for link in links:
                if frozenset((link.parent, link.child)) not in known and Link(
                        link.child, link.child_field, link.parent, link.parent_field) not in found:
                    found.setdefault(link, origin)
    ways = {(link.parent, link.child) for link in found}
    return {link: origin for link, origin in found.items() if (link.child, link.parent) not in ways}


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one."""
    _FOUND.clear()


def _said(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject], most: Optional[int]) -> Dict[Link, str]:
    """``origins``, the databases of the first ``most`` layers alone asked for theirs (None: of all of them)."""
    layers = list(layers)
    names = {layer.id(): layer for layer in layers}
    if len(names) < 2:
        return {}
    project = QgsProject.instance() if project is None else project
    keys, joined = _of_database(layers[:most])
    found: Dict[Link, str] = {}
    for origin, links in ((RELATION, declared(project)), (DATABASE, keys)):
        for link in links:
            if link.parent in names and link.child in names:
                found.setdefault(link, origin)
    found.update(_stated(names, joined | _joined(project.relationManager().relations().values())))
    return found


def origins(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """The links ``between`` ``layers``, in its order, and what says each: ``RELATION`` a relation of the project,
    ``DATABASE`` a foreign key, ``FORM`` the form of a field, ``JOIN`` a join."""
    return _said(layers, project, None)


def around(layer: QgsVectorLayer, project: Optional[QgsProject] = None) -> Dict[Link, str]:
    """``origins`` of the links ``layer`` has with the other layers of ``project``."""
    project = QgsProject.instance() if project is None else project
    others = [other for other in project.mapLayers().values()
              if isinstance(other, QgsVectorLayer) and other.isValid() and other.id() != layer.id()]
    return {link: origin for link, origin in _said([layer, *others], project, MOST_ASKED).items()
            if layer.id() in (link.parent, link.child)}


def between(layers: Iterable[QgsVectorLayer], project: Optional[QgsProject] = None) -> List[Link]:
    """The links between ``layers``, each once, those of the project first."""
    return list(origins(layers, project))
