# -*- coding: utf-8 -*-
"""
Layer facts - what the worker of a task knows of a layer without reading it.

A layer belongs to the thread it lives in (the main thread for a layer of the
project): QGIS 4.3 reports each accessor called from another thread, and a
layer removed meanwhile is read while it is deleted. A task therefore reads
the provider key, the source, the id and the name of its layers on the main
thread, when it is created (:func:`capture`), and what runs in its worker asks
them here (:func:`provider_key_of`, :func:`source_of`, :func:`id_of`,
:func:`name_of`) instead of the layer.

The layer itself still answers, exactly as before:

- on the main thread (nothing is cached there: a layer repointed is read again);
- for a layer no living task captured (a layer the worker created lives in the
  worker's thread, and is read there);
- for a deleted layer (its accessors raise ``RuntimeError``, which the callers
  already handle).

2026-12-30: the features of a layer are asked here too (:func:`layer_features`),
by all that a worker may run.

This is a PURE PYTHON module with NO QGIS dependencies: layers are duck-typed
(``providerType()``, ``source()``, ``id()``, ``name()``) and the host says how
a deleted layer is told (``is_deleted``).
"""
import threading
import weakref
from contextlib import contextmanager
from functools import wraps
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List, NamedTuple, Optional, Tuple


class Reading:
    """What the worker of a task reads in place of ``layer``, that only the thread it lives in may read; it answers as
    the layer does (infrastructure/utils/layer_reading.py)."""

    layer: Any = None


class LayerFacts(NamedTuple):
    """What was read of a layer when its task was created."""

    provider_key: Any
    source: Any
    layer_id: Any
    name: Any
    reading: Optional[Reading] = None


class LayerFactsSnapshot:
    """The facts of the layers of one task. The task keeps it, and releases it when it ends."""

    def __init__(self, layers: Iterable[Any], is_deleted: Optional[Callable[[Any], bool]] = None,
                 read: Optional[Callable[[Any], Any]] = None, not_for_workers: Optional[FrozenSet[str]] = None):
        """Read ``layers`` now (call it on the thread they live in).

        Args:
            layers: Layers to read; what is not a layer, or is deleted, is left out.
            is_deleted: Tells a layer deleted since (``sip.isdeleted`` in QGIS); None: never.
            read: Gives ``LayerFacts.reading`` of a layer; None: no layer has one.
            not_for_workers: The ids and the names of the layers whose features only the thread they live in may read.
        """
        self._is_deleted = is_deleted
        self.not_for_workers = not_for_workers
        # The layer is kept with its facts: the id() of a living object is never given to another one
        self._entries: Dict[int, Tuple[Any, LayerFacts]] = {}
        for layer in layers:
            if id(layer) in self._entries:  # of the project, and given to the task
                continue
            try:
                facts = LayerFacts(layer.providerType(), layer.source(), layer.id(), layer.name())
            except (AttributeError, RuntimeError):
                continue
            if read is not None:
                facts = facts._replace(reading=read(layer))
            self._entries[id(layer)] = (layer, facts)

    def __len__(self) -> int:
        return len(self._entries)

    def facts(self, layer: Any) -> Optional[LayerFacts]:
        """The facts read of ``layer``, None when it was not read here or is deleted since."""
        entry = self._entries.get(id(layer))
        if entry is None or entry[0] is not layer:
            return None
        if self._is_deleted is not None:
            try:
                if self._is_deleted(layer):
                    return None
            except (TypeError, RuntimeError):
                return None
        return entry[1]

    @contextmanager
    def read_first(self, is_canceled: Optional[Callable[[], bool]] = None) -> Iterator[None]:
        """In the worker of the task, while it runs: these facts are read before those of the other living tasks.

        2026-12-28: a layer registered during a filter has a later snapshot, without ``reading``.

        Args:
            is_canceled: That of the task, for what waits in this thread (:func:`task_is_canceled`).
        """
        _OWN.snapshot = self
        try:
            with canceled_with(is_canceled):
                yield
        finally:
            _OWN.snapshot = None

    def release(self) -> None:
        """Forget the layers (the task ended): they answer themselves again."""
        self._entries = {}
        with _LOCK:
            _SNAPSHOTS[:] = [ref for ref in _SNAPSHOTS if ref() not in (None, self)]


_LOCK = threading.Lock()
# The snapshots of the living tasks, the latest last. Weak: a task that never ran keeps nothing here.
_SNAPSHOTS: List[Any] = []
_OWN = threading.local()  # .snapshot, .is_canceled: those of the task this thread runs (read_first, canceled_with)


def capture(layers: Iterable[Any], is_deleted: Optional[Callable[[Any], bool]] = None,
            read: Optional[Callable[[Any], Any]] = None,
            not_for_workers: Optional[FrozenSet[str]] = None) -> LayerFactsSnapshot:
    """Read ``layers`` for a task being created, on the thread they live in.

    Returns:
        The snapshot: the task keeps it (the facts are forgotten with it) and
        calls :meth:`LayerFactsSnapshot.release` when it ends.
    """
    snapshot = LayerFactsSnapshot(layers, is_deleted, read, not_for_workers)
    with _LOCK:
        _SNAPSHOTS[:] = [ref for ref in _SNAPSHOTS if ref() is not None]
        _SNAPSHOTS.append(weakref.ref(snapshot))
    return snapshot


def in_a_worker() -> bool:
    """Whether this is another thread than the main one, where the layers of the project live."""
    return threading.get_ident() != threading.main_thread().ident


_WORKER_SOURCE: List[Callable[[Any], Any]] = []  # one at most: read_in_workers_from


def read_in_workers_from(source: Callable[[Any], Any]) -> None:
    """The host gives what a worker reads the features of a layer from (infrastructure/utils/layer_facts.py)."""
    _WORKER_SOURCE[:] = [source]


def feature_source(layer: Any) -> Any:
    """What the calling thread reads the features of ``layer`` from: ``layer``, or what the host gives to a worker.

    To be kept as long as its iterator, which gives nothing more, without a word, once it is gone: layer_features does.
    """
    return _WORKER_SOURCE[0](layer) if _WORKER_SOURCE and in_a_worker() else layer


def layer_features(layer: Any, request: Any = None) -> Iterable[Any]:
    """``layer.getFeatures(request)``, for code that a worker may run (:func:`feature_source`).

    What is read is kept as long as its features: the ``Reading`` of a layer no task took is held by nothing else, and
    gave none (2026-12-30).
    """
    source = feature_source(layer)
    if source is not layer or isinstance(layer, Reading):
        return _features_kept_with(source, request)
    return layer.getFeatures() if request is None else layer.getFeatures(request)


def _features_kept_with(source: Any, request: Any) -> Iterator[Any]:
    yield from source.getFeatures() if request is None else source.getFeatures(request)


def _facts_read(layer: Any) -> Iterator[LayerFacts]:
    """What the living tasks read of ``layer``: that of this thread first, then the latest reading."""
    if not in_a_worker():
        return
    own = getattr(_OWN, "snapshot", None)
    with _LOCK:
        references = list(_SNAPSHOTS)
    for reference in [lambda: own] + references[::-1]:
        snapshot = reference()
        facts = snapshot.facts(layer) if snapshot is not None else None
        if facts is not None:
            yield facts


def facts_of(layer: Any) -> Optional[LayerFacts]:
    """The facts a living task read of ``layer``; None on the main thread (the layer answers there)."""
    return next(_facts_read(layer), None)


def reading_of(layer: Any) -> Optional[Reading]:
    """``LayerFacts.reading`` of ``layer`` for a worker; None when no living task has it, and on the main thread."""
    return next((facts.reading for facts in _facts_read(layer) if facts.reading is not None), None)


def project_layer(layer: Any) -> Any:
    """The layer that ``layer`` stands for when it is a :class:`Reading`, else ``layer``: for finished()."""
    return layer.layer if isinstance(layer, Reading) else layer


def not_for_workers() -> Optional[FrozenSet[str]]:
    """The ids and the names of the layers whose features this thread may not read; None when no task said them."""
    snapshot = getattr(_OWN, "snapshot", None)
    return None if snapshot is None else snapshot.not_for_workers


@contextmanager
def canceled_with(is_canceled: Optional[Callable[[], bool]]) -> Iterator[None]:
    """In the worker of a task, while it runs: what waits in this thread gives up when ``is_canceled()`` says so."""
    _OWN.is_canceled = is_canceled
    try:
        yield
    finally:
        _OWN.is_canceled = None


def until_canceled(run: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """The ``run`` of a task, during which what waits in its thread stops once it is canceled (canceled_with)."""
    @wraps(run)
    def run_until_canceled(task: Any) -> Any:
        with canceled_with(task.isCanceled):
            return run(task)
    return run_until_canceled


def task_is_canceled() -> bool:
    """Whether the task this thread runs was canceled (:func:`canceled_with`)."""
    is_canceled = getattr(_OWN, "is_canceled", None)
    return is_canceled is not None and bool(is_canceled())


def provider_key_of(layer: Any) -> Any:
    """``layer.providerType()``, from the facts of its task in a worker."""
    facts = facts_of(layer)
    return layer.providerType() if facts is None else facts.provider_key


def source_of(layer: Any) -> Any:
    """``layer.source()``, from the facts of its task in a worker (the source it had when the task was created)."""
    facts = facts_of(layer)
    return layer.source() if facts is None else facts.source


def id_of(layer: Any) -> Any:
    """``layer.id()``, from the facts of its task in a worker."""
    facts = facts_of(layer)
    return layer.id() if facts is None else facts.layer_id


def name_of(layer: Any) -> Any:
    """``layer.name()``, from the facts of its task in a worker (the name it had when the task was created)."""
    facts = facts_of(layer)
    return layer.name() if facts is None else facts.name
