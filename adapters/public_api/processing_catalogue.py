"""Live Processing inventory. The cached records contain no QGIS objects."""
from __future__ import annotations

import logging
from copy import deepcopy
from functools import partial
from uuid import uuid4

from ...core.agent.processing_catalogue import MAX_PAGE, matching
from ..agent.account_gate import account_missing
from . import processing_tools as tools

logger = logging.getLogger("FilterMate.Processing")
_catalogue = None
_MAX_CHECKS = 10
_KINDS = {"outputRaster": "raster", "outputMesh": "mesh", "outputPointCloud": "pointcloud",
          "outputTable": "table", "outputFile": "file", "outputFolder": "file", "outputHtml": "file",
          "outputNumber": "number", "outputVector": "vector", "raster": "raster", "vector": "vector",
          "source": "vector", "pointcloud": "pointcloud", "mesh": "mesh"}


def _source_shapes():
    from qgis.core import Qgis, QgsProcessing

    scope = getattr(Qgis, "ProcessingSourceType", None)
    shapes = {}
    for enum, shape in (("VectorPoint", "point"), ("VectorLine", "line"), ("VectorPolygon", "polygon"),
                        ("VectorAnyGeometry", "vector"), ("Vector", "vector"), ("Raster", "raster"),
                        ("Mesh", "mesh"), ("PointCloud", "pointcloud")):
        value = getattr(scope, enum, getattr(QgsProcessing, "Type" + enum, None))
        if value is not None:
            shapes[int(value)] = shape
    return shapes


def _parameters(algorithm, source_shapes):
    rows = []
    for item in algorithm.parameterDefinitions():
        if tools._hidden(item) or item.isDestination():
            continue
        kind = item.type()
        data_types = getattr(item, "dataTypes", None)
        shapes = sorted({source_shapes[int(code)] for code in data_types() if int(code) in source_shapes}) \
            if callable(data_types) else []
        layer_type = getattr(item, "layerType", None)
        if not shapes and callable(layer_type):
            shape = source_shapes.get(int(layer_type()))
            if shape:
                shapes.append(shape)
        rows.append({"name": item.name(), "type": kind, "optional": tools._optional(item),
                     "geometries": shapes or ([_KINDS[kind]] if kind in _KINDS else [])})
    return rows


def _outputs(algorithm, source_shapes):
    rows = []
    for item in algorithm.outputDefinitions():
        kind = item.type()
        shape = _KINDS.get(kind, "")
        data_type = getattr(item, "dataType", None)
        if kind == "outputVector" and callable(data_type):
            shape = source_shapes.get(int(data_type()), shape)
        rows.append({"name": item.name(), "type": kind, "geometry": shape})
    return rows


class ProcessingCatalogue:
    def __init__(self, registry, project):
        self.registry = registry
        self._signals = []
        self._providers = {}
        self._provider_revisions = {}
        self._rows = None
        self._overview = []
        self._version = uuid4().hex
        self._availability = 0
        self._closed = False
        self._listen(registry, "providerAdded", self._provider_added, self._signals)
        self._listen(registry, "providerRemoved", self._provider_removed, self._signals)
        self._listen(project, "readProject", self.invalidate, self._signals)
        self._listen(project, "cleared", self.invalidate, self._signals)
        for provider in registry.providers():
            self._watch(provider)

    @staticmethod
    def _listen(owner, name, handler, connections):
        signal = getattr(owner, name, None)
        if signal is not None:
            signal.connect(handler)
            connections.append((signal, handler))

    @staticmethod
    def _disconnect(connections):
        for signal, handler in connections:
            try:
                signal.disconnect(handler)
            except (TypeError, RuntimeError):
                pass  # QGIS may have deleted the provider before notifying its removal.
        connections.clear()

    def _watch(self, provider):
        provider_id = provider.id()
        connections = []
        self._provider_revisions[provider_id] = uuid4().hex
        self._listen(provider, "algorithmsLoaded", partial(self._provider_reloaded, provider_id), connections)
        self._providers[provider_id] = connections

    def _provider_reloaded(self, provider_id, *_):
        self._provider_revisions[provider_id] = uuid4().hex
        self.invalidate()

    def provider_revision(self, provider_id):
        return self._provider_revisions.get(provider_id, "")

    def _provider_added(self, provider_id):
        self.invalidate()
        provider = self.registry.providerById(provider_id)
        if provider is not None and provider_id not in self._providers:
            self._watch(provider)

    def _provider_removed(self, provider_id):
        # Removing the provider destroys its QObject and its signal connections.
        self._providers.pop(provider_id, None)
        self._provider_revisions.pop(provider_id, None)
        self.invalidate()

    def invalidate(self, *_):
        self._rows = None
        self._version = uuid4().hex
        self._availability = 0

    def close(self):
        for connections in self._providers.values():
            self._disconnect(connections)
        self._providers.clear()
        self._provider_revisions.clear()
        self._disconnect(self._signals)

    def _snapshot(self):
        # An account signed in or out changes what the algorithms of FilterMate answer (account_gate).
        closed = account_missing()
        if closed != self._closed:
            self._closed = closed
            self.invalidate()
        if self._rows is not None:
            return self._rows
        source_shapes = _source_shapes()
        providers = sorted(self.registry.providers(), key=lambda provider: provider.id())
        self._overview = [{"id": provider.id(), "name": tools._plain(provider.name(), 120),
                           "active": provider.isActive(), "algorithm_count": len(provider.algorithms())}
                          for provider in providers]
        rows = {}
        for algorithm in self.registry.algorithms():
            provider = algorithm.provider()
            deprecated, hidden = tools._registration_flags(algorithm)
            algorithm_id = algorithm.id()
            try:
                problem = tools._registration_problem(algorithm, deprecated, hidden)
                inputs = _parameters(algorithm, source_shapes)
                outputs = _outputs(algorithm, source_shapes)
            except Exception:
                logger.debug("Could not read the Processing signature for %s", algorithm_id, exc_info=True)
                problem, inputs, outputs = "The provider could not read this algorithm's signature.", [], []
            row = {
                "id": algorithm_id, "name": tools._plain(algorithm.displayName(), 180),
                "provider": provider.id() if provider is not None else "",
                "provider_name": tools._plain(provider.name(), 120) if provider is not None else "",
                "group": tools._plain(algorithm.group(), 120),
                "keywords": [tools._plain(tag, 80) for tag in algorithm.tags()[:32]],
                "hidden": hidden, "deprecated": deprecated, "model": tools._is_model(algorithm),
                "status": "obsolete" if deprecated else "unavailable" if problem else "unchecked",
                "reason": tools._plain(problem, 350),
                "inputs": inputs, "outputs": outputs,
            }
            rows[row["id"]] = row
        self._rows = rows
        return rows

    def overview(self):
        rows = self._snapshot()
        return deepcopy(self._overview), len(rows)

    def models(self):
        """List registered models without validating each one or loading model files ourselves."""
        keys = ("id", "name", "provider", "provider_name", "group")
        return [{key: row[key] for key in keys} for row in self._snapshot().values() if row["model"]]

    def _check(self, row, algorithm):
        if row["deprecated"]:
            return
        try:
            reason = tools._why_not(algorithm)
        except Exception:
            logger.debug("Could not check Processing availability for %s", row["id"], exc_info=True)
            reason = "The provider could not check this algorithm."
        status = "unavailable" if reason else "eligible"
        if row["status"] != status:
            self._availability += 1
        row.update(status=status, reason=tools._plain(reason, 350))

    def detail(self, algorithm_id: str):
        algorithm = self.registry.algorithmById(algorithm_id)
        if algorithm is None:
            provider, separator, _ = algorithm_id.partition(":")
            answer = {"id": algorithm_id, "status": "not_registered"}
            if separator:
                answer["provider_registered"] = self.registry.providerById(provider) is not None
            return answer
        row = self._snapshot().get(algorithm.id())
        if row is None:
            self.invalidate()
            row = self._snapshot()[algorithm.id()]
        self._check(row, algorithm)
        detail = deepcopy(row)
        if row["model"]:
            detail["steps"] = [{"id": key, "algorithm_id": child.algorithmId()}
                               for key, child in tools._children(algorithm).items()]
        return detail

    def search(self, query="", provider="", geometry="", status="", include_hidden=True,
               limit=12, offset=0, revision="", check=False):
        version = f"{self._version}.{self._availability}" if status else self._version
        if revision != version:
            offset = 0
        limit = max(1, min(int(limit), MAX_PAGE))
        offset = max(0, int(offset))
        rows = matching(self._snapshot().values(), query, provider, geometry, status, include_hidden)
        page = rows[offset:offset + limit]
        if check and not status:
            for row in page[:_MAX_CHECKS]:
                if row["status"] == "unchecked":
                    algorithm = self.registry.algorithmById(row["id"])
                    if algorithm is not None:
                        self._check(row, algorithm)
        # Return compact summaries here and the complete signature on demand.
        keys = ("id", "name", "provider", "group", "hidden", "deprecated", "status", "reason")
        summaries = [{**{key: row[key] for key in keys},
                      "geometries": sorted({item["geometry"] for item in row["outputs"] if item["geometry"]})}
                     for row in page]
        return {"algorithms": summaries, "total": len(rows), "offset": offset, "revision": version,
                "restarted": bool(revision and revision != version),
                "next_offset": offset + limit if offset + limit < len(rows) else None}


def catalogue() -> ProcessingCatalogue:
    from qgis.core import QgsProject

    global _catalogue
    registry = tools._registry()
    if _catalogue is None or _catalogue.registry is not registry:
        close_catalogue()
        _catalogue = ProcessingCatalogue(registry, QgsProject.instance())
    return _catalogue


def close_catalogue():
    global _catalogue
    if _catalogue is not None:
        _catalogue.close()
        _catalogue = None
