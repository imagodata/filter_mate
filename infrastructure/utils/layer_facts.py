# -*- coding: utf-8 -*-
"""
Layer facts for the workers of FilterMate's tasks (2026-11-20).

A worker asked each layer of the project its provider, its source, its id and
its name: QGIS 4.3 reports each of those calls ("providerType ... is run from a
different thread than the object lives in"), and a layer removed under a
running task was read while QGIS deleted it. They are read on the main thread
when a task is created (:func:`capture_layer_facts`) and the code that runs in
the worker asks ``filtermate_core.domain.layer_facts`` (``provider_key_of``,
``source_of``, ``id_of``, ``name_of``), which answers from that reading there
and from the layer itself everywhere else.

2026-12-28: a memory layer is not read in a worker at all, whatever is asked of
it: :func:`worker_layer` gives what stands for it there, where a layer of the
project comes in.

2026-12-30: the features of the other layers are read there from a source made
as the main thread changes nothing, from QGIS 4.4 on
(``layer_facts.layer_features``).
"""

import logging
from functools import partial
from typing import Any, Callable, FrozenSet, Iterable, Optional, Set

try:
    from ...filtermate_core.domain import layer_facts
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain import layer_facts

from .layer_reading import FeatureReading, LayerReading
from .validation_utils import is_sip_deleted

logger = logging.getLogger('FilterMate.Infrastructure.LayerFacts')


MAIN_THREAD_SECONDS = 60  # the most a worker waits for the main thread
PROJECT_IN_EVERY_SOURCE = 40300  # QGIS 4.4 and its development versions: _worker_source


def memory_layer_names(layers: Iterable[Any]) -> FrozenSet[str]:
    """Main thread: the ids and the names of the layers of the project whose features a worker may not read: the memory
    layers, and those QGIS reads one for (a join, a calculated field, the query of a virtual layer)."""
    vectors = [layer for layer in layers if hasattr(layer, 'vectorJoins') and not is_sip_deleted(layer)]
    if not any(layer.providerType() == 'memory' for layer in vectors):
        return frozenset()
    from ...adapters.qgis.main_thread_reads import read_on_main
    names: Set[str] = set()
    found = [layer for layer in vectors if layer.providerType() in ('memory', 'virtual')]
    others = [layer for layer in vectors if layer not in found]
    while found:  # what looks into the layers found last is found next
        for layer in found:
            names.update((layer.id(), layer.name()))
        found = [layer for layer in others if any(join.joinLayerId() in names for join in layer.vectorJoins())
                 or any(read_on_main(layer, names))]
        others = [layer for layer in others if layer not in found]
    return frozenset(names)


def _reading(wanted: FrozenSet[str], names: FrozenSet[str], layer: Any) -> Any:
    """Main thread: what the worker of a task reads the features of ``layer`` from; None for a layer not ``wanted``."""
    if layer.id() not in wanted:
        return None
    try:
        return FeatureReading(layer, names)
    except Exception as exc:  # this one is asked for again by the worker, the others have theirs
        logger.warning(f"The features of {layer.name()} were not taken: {exc}")
        return None


def capture_layer_facts(layers: Iterable[Any] = (),
                        read: Iterable[str] = ()) -> Optional[layer_facts.LayerFactsSnapshot]:
    """Main thread: read the layers of the project, and ``layers``, for the worker of a task being created.

    Args:
        layers: Layers the task is given that may not be in the project (yet, or any more).
        read: The ids of the layers whose features the worker reads: those it may not read in the project (a memory
            layer) are taken here, in a time that does not grow with them (layer_reading.FeatureReading).

    Returns:
        The snapshot the task keeps and releases in finished(), None when the project cannot be read
        (the worker then reads the layers themselves, and asks the main thread for the memory layers).
    """
    try:
        from qgis.core import QgsProject
        found = list(QgsProject.instance().mapLayers().values())
        found.extend(layer for layer in layers if not isinstance(layer, str))
        names = memory_layer_names(found)
        wanted = names.intersection(read)
        return layer_facts.capture(found, is_sip_deleted, partial(_reading, wanted, names) if wanted else None, names)
    except Exception as exc:  # catch-all safety net: a task must start without them
        logger.debug(f"Layer facts not captured: {exc}")
        return None


def on_main_thread(function: Callable, *args: Any) -> Any:
    """``function(*args)`` on the main thread, for the worker of a task, which waits for it.

    Raises:
        TimeoutError: The main thread did not take it (it may be waiting for this very task to end), or the task is
            canceled. Nothing was called.
    """
    return _asked(partial(_main_thread().run_on_main_thread, function, *args))


def where_it_lives(function: Callable[[Any], Any], layer: Any) -> Any:
    """``function(layer)``, that reads the project with ``layer``, for the worker of a task: on the main thread, or here for
    a layer the worker made, which only its thread may read; the main thread waits meanwhile, and changes nothing.

    Raises:
        TimeoutError: on_main_thread.
    """
    from qgis.PyQt.QtCore import QThread
    if layer.thread() != QThread.currentThread():
        return on_main_thread(function, layer)
    let_go = _asked(_main_thread().hold_main_thread)
    try:
        return function(layer)
    finally:
        let_go()


def _main_thread() -> Any:
    try:
        from ...filtermate_api.accessors import main_thread
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_api.accessors import main_thread
    return main_thread


def _asked(ask: Callable) -> Any:
    """What the main thread answers to ``ask(timeout=...)``, asked until it does or the task is canceled."""
    for _ in range(MAIN_THREAD_SECONDS):
        if layer_facts.task_is_canceled():
            break
        try:
            return ask(timeout=1.0)
        except _main_thread().QGISBusy:
            continue
    raise TimeoutError("The main thread did not answer the worker of a task")


def _worker_source(layer: Any) -> Any:
    """What a worker reads the features of ``layer`` from (``layer_facts.feature_source``): ``layer``, and from QGIS 4.4
    on a source made of it now, as the main thread changes nothing (where_it_lives).

    2026-12-30: QGIS 4.4 crashed when a layer, any one, came or left while a filter read another. Since that version all
    that reads a layer (QgsVectorLayerFeatureSource) takes the variables of the project first, for a layer the worker
    made too, and makes them when there are none; the main thread throws them away each time a layer is added or
    removed, and nothing keeps the two apart. The features read are the same.

    Raises:
        TimeoutError: The task is canceled, or the main thread did not answer: the layer is not read here instead, the
            main thread may be changing the project.
    """
    from qgis.core import QgsVectorLayer
    if not project_is_read_with_a_layer() or not isinstance(layer, QgsVectorLayer):
        return layer
    return where_it_lives(_source_made_now, layer)


def project_is_read_with_a_layer() -> bool:
    """Whether this QGIS reads the project to make a source of the features of a layer: a worker makes none itself."""
    from qgis.core import Qgis
    return Qgis.QGIS_VERSION_INT >= PROJECT_IN_EVERY_SOURCE


def _source_made_now(layer: Any) -> Any:
    from .layer_reading import source_for_workers
    return source_for_workers(layer) if layer.isValid() else layer


layer_facts.read_in_workers_from(_worker_source)


def worker_layer(layer: Any) -> Any:
    """``layer``; for a memory layer of the project, in a worker, what stands for it there (layer_reading.FeatureReading).

    Taken when the task was created, or now by the main thread when it was not (2026-12-28): the worker never reads
    the features of a memory layer in the project, where the main thread changes them. What a task took already (a
    LayerReading: that of the registration too) is given back.

    Raises:
        SourceSelectionError: The main thread did not answer: refused, in a text for the user.
    """
    if layer is None or isinstance(layer, LayerReading) or not layer_facts.in_a_worker():
        return layer
    facts = layer_facts.facts_of(layer)
    if facts is not None and facts.provider_key != 'memory':
        return layer
    reading = layer_facts.reading_of(layer)
    if reading is not None:
        return reading
    from qgis.PyQt.QtCore import QThread
    if layer.thread() == QThread.currentThread():  # the worker made it
        return layer
    try:
        return on_main_thread(_read_now, layer)
    except TimeoutError as exc:
        from ...adapters.backends.source_refusal import source_selection_refusal
        raise source_selection_refusal(layer_facts.name_of(layer), unreadable=True) from exc


def _read_now(layer: Any) -> Any:
    if layer.providerType() != 'memory':
        return layer
    from qgis.core import QgsProject
    return FeatureReading(layer, memory_layer_names([layer, *QgsProject.instance().mapLayers().values()]))


def layer_to_export(layer: Any) -> Any:
    """``layer``, or in a worker a memory layer of its own with the same features, style and metadata when it may not
    read those of ``layer`` in the project (2026-12-28): QGIS writes a layer, not a reading."""
    read = layer_facts.reading_of(layer) or worker_layer(layer)
    return read.to_layer(styled=True) if isinstance(read, layer_facts.Reading) else read


def with_project_layers(function: Callable, layers: Iterable[Any]) -> Any:
    """``function(layers)``: writes the styles of layers that are exported. When one of them stands for a memory layer in
    a worker, on the main thread and with the layers of the project: a style holds the relations of the project, that
    no other layer knows, and QGIS reads the layer itself to write it.

    Raises:
        TimeoutError: on_main_thread.
    """
    layers = list(layers)
    if not any(isinstance(layer, layer_facts.Reading) for layer in layers):
        return function(layers)
    return on_main_thread(function, [layer_facts.project_layer(layer) for layer in layers])


def release_layer_facts(snapshot: Optional[layer_facts.LayerFactsSnapshot]) -> None:
    """Main thread, when the task ends: its layers answer for themselves again."""
    if snapshot is not None:
        snapshot.release()
