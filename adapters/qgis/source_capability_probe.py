# -*- coding: utf-8 -*-
"""
Source capability of a QGIS layer (see filtermate_core.domain.source_capability).

:func:`capability_for_layer` classifies ``layer.providerType()`` and
``layer.source()`` once per (layer id, source): a layer whose source
changes (a raster cut to a VRT, a layer repointed) is classified again.
Every QGIS call is guarded: the module loads and answers under test mocks.
In the worker of a task the three are those the task read on the main thread
when it was created (``filtermate_core.domain.layer_facts``).

It also proves the stable key of a local layer (filtermate_core.domain.stable_key):
:func:`key_field_is_unique` reads one field of every feature (in a task, or
MAIN_THREAD_SECONDS at most on the main thread) and :func:`stable_key_for_layer`
picks the key.
"""
import logging
import sqlite3
import threading
import time
from contextlib import closing
from typing import Any, Dict, Optional, Tuple
from urllib.request import pathname2url

try:
    from ...filtermate_core.domain.source_capability import SourceCapability, classify
    from ...filtermate_core.domain.stable_key import FEATURE_ID, FEATURE_ID_KEY, NONE, KeyChoice, choose_key
    from ...filtermate_core.filter.pk_formatter import is_null_value
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.source_capability import SourceCapability, classify
    from filtermate_core.domain.stable_key import FEATURE_ID, FEATURE_ID_KEY, NONE, KeyChoice, choose_key
    from filtermate_core.filter.pk_formatter import is_null_value

try:
    from ...filtermate_core.domain.layer_facts import id_of, layer_features, provider_key_of, source_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import id_of, layer_features, provider_key_of, source_of

logger = logging.getLogger(__name__)

_CACHE: Dict[Tuple[str, str], SourceCapability] = {}
_CACHE_MAX = 512
# Proving a key unique reads one attribute of every feature: above this many features the
# field stays unproven (the layer is then keyed by its feature id).
UNIQUE_SCAN_MAX_FEATURES = 500000
# Seconds of the main thread the proofs of one key may take (2026-12-28): past them the key stays unproven, and is
# proven by the next task that asks for it.
MAIN_THREAD_SECONDS = 1.0
_CLOCK_EVERY = 1000  # features read between two looks at the clock
_UNIQUE_CACHE: Dict[Tuple[Any, ...], Optional[bool]] = {}
_FORGOTTEN: Dict[str, int] = {}  # layer id -> how many times its verdicts were forgotten: a scan running then keeps none
_SAVED: Dict[str, int] = {}  # layer id -> how many times its edits were saved
_VIEWS: Dict[str, bool] = {}  # source of a layer, without its subset -> whether it is a view
# Databases that OGR opens: their subset is SQL of their own, where FID is a column like another
_DATABASES = ('postgresql', 'postgresql/postgis', 'mysql', 'mssqlspatial', 'oci', 'odbc', 'pgeo', 'hana')


def clear_capability_cache() -> None:
    """Forget every classification and key verdict (tests, project change)."""
    _CACHE.clear()
    _UNIQUE_CACHE.clear()
    _VIEWS.clear()


def forget_keys(layer_id: str, saved: bool = False) -> None:
    """Forget the key verdicts of a layer: its data changed (2026-12-28, see adapters.qgis.key_verdicts), by edits
    ``saved`` in QGIS or not."""
    _FORGOTTEN[layer_id] = _FORGOTTEN.get(layer_id, 0) + 1
    _SAVED[layer_id] = _SAVED.get(layer_id, 0) + saved
    for key in [key for key in list(_UNIQUE_CACHE) if key[0] == layer_id]:
        _UNIQUE_CACHE.pop(key, None)


def data_turns(layer_id: str) -> int:
    """How many times the data of a layer changed (``forget_keys``): what was read of them at another turn is old."""
    return _FORGOTTEN.get(layer_id, 0)


def edits_saved(layer_id: str) -> int:
    """How many times the edits of a layer were saved: not each time its data were only read anew (Refresh)."""
    return _SAVED.get(layer_id, 0)


def _is_raster(layer: Any) -> bool:
    try:
        from qgis.core import QgsRasterLayer, QgsVectorLayer
    except ImportError:
        return False
    if not isinstance(QgsRasterLayer, type) or QgsRasterLayer is QgsVectorLayer:  # mocked qgis.core
        return False
    try:
        return isinstance(layer, QgsRasterLayer)
    except TypeError:
        return False


def capability_for_layer(layer: Any) -> Optional[SourceCapability]:
    """The :class:`SourceCapability` of ``layer``, None for no layer / a deleted one."""
    if layer is None:
        return None
    try:
        layer_id = id_of(layer)
        provider_key = provider_key_of(layer)
        source = source_of(layer)
    except (RuntimeError, AttributeError) as exc:
        logger.debug(f"Source capability unavailable: {exc}")
        return None
    if not isinstance(provider_key, str):
        provider_key = ''
    if not isinstance(source, str):
        source = ''
    key = (str(layer_id), provider_key + '\n' + source)
    capability = _CACHE.get(key)
    if capability is None:
        capability = classify(provider_key, source, _is_raster(layer))
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = capability
    return capability


def _data_key(layer: Any, layer_id: Optional[str] = None) -> Tuple[str, str]:
    """(layer id, source without its OGR subset): the data a key verdict is about."""
    source = source_of(layer)
    source = source if isinstance(source, str) else ''
    return str(layer_id or id_of(layer)), source.split('|subset=', 1)[0]


def _storage(layer: Any) -> Optional[str]:
    """The format of a layer read by OGR, in lower case; None for another provider."""
    try:
        return layer.dataProvider().storageType().lower() if provider_key_of(layer) == 'ogr' else None
    except (RuntimeError, AttributeError):
        return None


def _is_sqlite(storage: str) -> bool:
    return any(name in storage for name in ('gpkg', 'geopackage', 'sqlite'))


def reads_ogr_sql(layer: Any) -> bool:
    """Whether the subset of ``layer`` is read by OGR SQL: a file, but for GeoPackage and SQLite."""
    storage = _storage(layer)
    return storage is not None and not _is_sqlite(storage) and storage not in _DATABASES


def folds_case(layer: Any) -> bool:
    """Whether the SQL that reads the subset of ``layer`` finds "ab" and "AB" equal: OGR SQL and MySQL do."""
    storage = _storage(layer)
    return storage is not None and not _is_sqlite(storage)


def _in_source(fields: Any, index: int) -> bool:
    """Whether the field ``index`` is one of the source: its subset reads neither a joined nor a virtual field."""
    try:
        origin = fields.fieldOrigin(index)
        return int(getattr(origin, 'value', origin)) == 1  # QgsFields.OriginProvider, Qgis.FieldOrigin.Provider
    except (AttributeError, TypeError, ValueError):
        return True


def _holds_a_day(field: Any) -> bool:
    """Whether ``field`` holds a date, a time or both: each format writes them its own way, no list finds them."""
    try:
        kind = field.type()
        return int(getattr(kind, 'value', kind)) in (14, 15, 16)  # QMetaType.QDate, QTime, QDateTime
    except (AttributeError, TypeError, ValueError):
        return False


def key_fields(layer: Any) -> list:
    """The names of the fields a key list of ``layer`` can be written on: its source has them, and finds their values.

    2026-12-27: a virtual field "fid" was read by OGR SQL as the feature id, which its values are not; '""' is an error
    there, and a backslash is not written alike by each GDAL. 2026-12-28: no date is listed (_holds_a_day).
    """
    fields = layer.fields()
    names = [field.name() for index, field in enumerate(fields) if _in_source(fields, index) and not _holds_a_day(field)]
    if reads_ogr_sql(layer):
        names = [name for name in names if '"' not in name and '\\' not in name]
    return names


def declares_unproven_key(layer: Any) -> bool:
    """Whether the key ``layer`` declares is still to be proven: that of a view of a GeoPackage or SQLite file.

    2026-12-28: GDAL takes for the key of a view its column "fid", which a join repeats: a feature chosen kept those
    of the same number. Asked of the file once: False when it cannot say.
    """
    storage = _storage(layer)
    if storage is None or not _is_sqlite(storage):
        return False
    try:
        source = _data_key(layer)[1]
        if not layer.primaryKeyAttributes():
            return False
    except (RuntimeError, AttributeError):
        return False
    if source not in _VIEWS:
        path, *options = source.split('|')
        table = next((option[len('layername='):] for option in options if option.lower().startswith('layername=')), None)
        asked = ('name = ? COLLATE NOCASE', (table,)) if table else (
            'name IN (SELECT table_name FROM gpkg_contents)', ())  # the only layer of its file, most often
        try:
            with closing(sqlite3.connect(f"file:{pathname2url(path)}?mode=ro", uri=True, timeout=0)) as database:
                found = database.execute(
                    f"SELECT 1 FROM sqlite_master WHERE type = 'view' AND {asked[0]}", asked[1]).fetchone()  # nosec B608 - fixed texts
        except (sqlite3.Error, OSError, ValueError):
            return False
        _VIEWS[source] = found is not None
    return _VIEWS[source]


def renumbers_ids(layer: Any) -> bool:
    """Whether a feature id of ``layer`` may be that of another feature: a view of a GeoPackage without a sure key.

    2026-12-27: without a key they are the rows of the answer. Those read through a rectangle, through a filter, or
    without the key SQLite has an index for, asked again for their key, gave those of other features. 2026-12-28: those
    a view reads in its column "fid" may repeat (declares_unproven_key).
    """
    storage = _storage(layer)
    if storage is None or not _is_sqlite(storage):
        return False
    return not layer.primaryKeyAttributes() or declares_unproven_key(layer)


def reads_beyond_source(layer: Any, names: Any) -> bool:
    """Whether one of the fields ``names`` is a virtual or joined field of ``layer``: its subset does not find it.

    2026-12-28: a virtual field "fid" was read by OGR SQL as the feature id, any other by SQLite as a text.
    """
    fields = layer.fields()
    found = [fields.lookupField(name) for name in names]
    return any(index >= 0 and not _in_source(fields, index) for index in found)


def feature_ids_refusal(layer: Any) -> str:
    """Why the subset of ``layer`` cannot list its feature ids, as said to the user; '' where it can.

    2026-12-27 (measured with GDAL 3.4, 3.10 and 3.12): OGR SQL reads ``FID``,
    in capitals, as the feature id, even next to a field ``fid``; not in a file
    that has a field of exactly that name: no spelling reaches the id there,
    each one reads the field. A GeoPackage or SQLite layer that declares no key
    (a view) has no column for it: ``"fid"`` is the text 'fid' to SQLite, which
    keeps nothing and says no error. 2026-12-28: nor has a SpatiaLite layer, or
    one of a database that OGR opens; and the key a view declares may repeat.
    """
    storage = _storage(layer)
    ogr_sql = reads_ogr_sql(layer)
    try:
        if storage is None and provider_key_of(layer) != 'spatialite':
            return ''
        fields = layer.fields()
        if ogr_sql:
            hidden = any(field.name() == 'FID' and _in_source(fields, index) for index, field in enumerate(fields))
        else:
            hidden = not layer.primaryKeyAttributes() or declares_unproven_key(layer)
        name = layer.name()
    except (RuntimeError, AttributeError, TypeError):
        return ''
    if not hidden:
        return ''
    from qgis.PyQt.QtCore import QCoreApplication
    if ogr_sql:
        return QCoreApplication.translate(
            "AttributeFilterExecutor",
            "{0}: the features of this layer cannot be listed in its filter. Its field “FID” hides the number of "
            "each one. Rename this field, then filter again."
        ).format(name)
    return QCoreApplication.translate(
        "AttributeFilterExecutor",
        "{0}: the features of this layer cannot be listed in its filter. No field tells them apart. Add a field with a "
        "different value for each one (a number named “id”, for example), then filter again."
    ).format(name)


def key_field_is_unique(layer: Any, name: str, scan: bool = True, layer_id: Optional[str] = None,
                        deadline: Optional[float] = None, again: bool = False) -> Optional[bool]:
    """Whether every feature has a value of ``name``, all different: True, False or None (unknown).

    One scan of the field per layer and data source, stopped at the first
    repeated or NULL value or past UNIQUE_SCAN_MAX_FEATURES; remote layers are
    never scanned (None). A scan through a subset string only proves
    duplicates (a value unique inside the subset may repeat outside it):
    True is then reported as None. ``scan=False`` answers from the cache only.

    2026-12-27: a file is read without its subset. A verdict that stays
    unknown through a subset is kept for the filtered layer alone: it was
    remembered for the layer once the filter was gone. Texts that OGR SQL
    finds equal ("ab", "AB") are the same value.

    Args:
        layer: The layer.
        name: The field.
        scan: False to answer from the verdicts known, without a read.
        layer_id: The id its verdicts are kept under, when ``layer`` is a copy of the layer of that id.
        deadline: When the main thread stops reading (time.monotonic); MAIN_THREAD_SECONDS from now without it.
        again: True to read again a key known not to be unique: no signal of QGIS says that another program put its
            table right. That verdict stays when the reading gives none.
    """
    try:
        layer_id, source = _data_key(layer, layer_id)
        subset = (layer.subsetString() or '').strip()
    except (RuntimeError, AttributeError):
        return None
    whole = (layer_id, source, name)
    filtered = whole + ('filtered',)
    for cache_key in (whole, filtered) if subset else (whole,):
        if cache_key in _UNIQUE_CACHE and not (again and _UNIQUE_CACHE[cache_key] is False):
            return _UNIQUE_CACHE[cache_key]
    if not scan:
        return None
    capability = capability_for_layer(layer)
    if capability is None or capability.is_remote:
        return None
    if threading.current_thread() is not threading.main_thread():
        deadline = None
    elif deadline is None:
        deadline = time.monotonic() + MAIN_THREAD_SECONDS
    started = data_turns(layer_id)
    try:
        from qgis.core import QgsFeatureRequest
        fields = layer.fields()
        if fields.indexOf(name) < 0:
            return None
        # The key a view declares has no other proof: read whatever its size
        most = None if declares_unproven_key(layer) else UNIQUE_SCAN_MAX_FEATURES
        whole_layer = _without_subset(layer) if subset else None
        # lower() folds "é" too, which OGR SQL does not: that only refuses a key it could have had
        folded = folds_case(layer)
        request = QgsFeatureRequest()
        no_geometry = getattr(getattr(QgsFeatureRequest, 'Flag', None), 'NoGeometry', None)
        if no_geometry is not None:
            request.setFlags(no_geometry)
        request.setSubsetOfAttributes([name], fields)
        if most is not None:
            request.setLimit(most + 1)
        seen = set()
        verdict: Optional[bool] = True
        read = _own_reading(layer) if whole_layer is None else whole_layer
        for count, feature in enumerate(layer_features(read, request), start=1):
            if most is not None and count > most:
                verdict = None
                break
            if deadline is not None and count % _CLOCK_EVERY == 0 and time.monotonic() > deadline:
                logger.debug(f"Key scan of '{name}' left to a task after {count} features")
                return None
            value = feature[name]
            if is_null_value(value):
                verdict = False
                break
            if folded and isinstance(value, str):
                if '\ufffd' in value:  # not read in the encoding of the file: written so, it is not found again
                    verdict = False
                    break
                value = value.lower()
            try:
                marker = value if not isinstance(value, float) or value == value else repr(value)
                hash(marker)
            except TypeError:
                marker = repr(value)
            if marker in seen:
                verdict = False
                break
            seen.add(marker)
    except Exception as exc:  # nosec B110 - an unreadable field is no proven key
        logger.debug(f"Key scan of '{name}' failed: {exc}")
        return None
    cache_key = whole
    if verdict is not False and subset and whole_layer is None:
        verdict, cache_key = None, filtered
    if data_turns(layer_id) != started:  # its data changed meanwhile
        return verdict
    if len(_UNIQUE_CACHE) >= _CACHE_MAX:
        _UNIQUE_CACHE.clear()
    _UNIQUE_CACHE[cache_key] = verdict
    return verdict


def _own_reading(layer: Any) -> Any:
    """source_refusal.own_reading: what a worker reads the features of ``layer`` from."""
    try:
        from ..backends.source_refusal import own_reading
    except ImportError:  # loaded outside the plugin package (unit tests)
        return layer
    return own_reading(layer)


def _without_subset(layer: Any) -> Any:
    """A second layer on the file of ``layer``, its subset left out; None for another provider, or when it fails."""
    if provider_key_of(layer) != 'ogr':
        return None
    try:
        from ..backends.source_refusal import unfiltered_copy
    except ImportError:  # loaded outside the plugin package (unit tests)
        return None
    return unfiltered_copy(layer)


def stable_key_for_layer(layer: Any, scan: bool = True, layer_id: Optional[str] = None) -> KeyChoice:
    """The stable key of ``layer`` (filtermate_core.domain.stable_key), its capability applied.

    A local layer without a proven key is keyed by its feature id, except
    where a subset cannot list feature ids (virtual layer, web service, some
    files: feature_ids_refusal): there the choice is ``none`` (no key list).
    ``layer_id``: see key_field_is_unique.
    """
    capability = capability_for_layer(layer)
    deadline = time.monotonic() + MAIN_THREAD_SECONDS  # for all its fields

    def is_unique(name):
        return key_field_is_unique(layer, name, scan, layer_id, deadline)

    try:
        fields = layer.fields()
        names = key_fields(layer)
        try:
            declared = [fields.at(index).name() for index in layer.primaryKeyAttributes()]
        except (RuntimeError, AttributeError, IndexError, TypeError):
            declared = []
        if declared and declares_unproven_key(layer):
            declared = [name for name in declared if is_unique(name) is True]
    except (RuntimeError, AttributeError, TypeError):
        names, declared = [], []
    local = capability is None or not capability.is_remote
    choice = choose_key(names, declared, local=local, is_unique=is_unique)
    lists_ids = (capability is None or capability.lists_feature_ids) and not feature_ids_refusal(layer)
    if choice.origin == FEATURE_ID and not lists_ids:
        return KeyChoice(None, NONE)
    if choice.origin == NONE and lists_ids:
        return KeyChoice(FEATURE_ID_KEY, FEATURE_ID)
    return choice


def keeps_key(layer: Any, name: Optional[str]) -> bool:
    """Whether ``name``, the key kept for ``layer`` (PROJECT_LAYERS), still tells its features apart.

    2026-12-28: it was chosen when the layer was registered: by a version that took a virtual field or the "fid" of a
    view, through a filter, or before its data changed. A key that cannot be proven either way is kept.
    """
    if not name or name not in [field.name() for field in layer.fields()]:  # the feature id
        return not feature_ids_refusal(layer)
    if name not in key_fields(layer):
        return False
    fields = layer.fields()
    if name in [fields.at(index).name() for index in layer.primaryKeyAttributes()] and not declares_unproven_key(layer):
        return True
    return key_field_is_unique(layer, name) is not False


def is_remote_layer(layer: Any) -> bool:
    """True for a layer read from a web service or a remote file."""
    capability = capability_for_layer(layer)
    return bool(capability and capability.is_remote)


def counts_cheaply(layer: Any) -> bool:
    """Whether ``layer.featureCount()`` may run on the main thread (False for a web service...)."""
    capability = capability_for_layer(layer)
    return capability is None or capability.counts_cheaply


def feature_count_or_none(layer: Any) -> Optional[int]:
    """``layer.featureCount()``, or None when it would be a network request (see counts_cheaply)."""
    if layer is None or not counts_cheaply(layer):
        return None
    try:
        return layer.featureCount()
    except (RuntimeError, AttributeError):
        return None


def shown_feature_count_or_none(layer: Any) -> Optional[int]:
    """The number of features to tell the user; None when it is a network request or cannot be made exact.

    ``featureCount()`` of a GeoPackage may ignore its subset (see ``feature_count``): a number shown after a
    filter is counted exactly there, or not shown. Limits and thresholds keep ``feature_count_or_none``:
    the count of the provider is never under the real one, but what PostgreSQL only guesses: a limit that alone
    keeps the main thread from reading too much takes ``feature_count.count_up_to``.
    """
    if layer is None or not counts_cheaply(layer):
        return None
    try:
        from .feature_count import exact_feature_count
    except ImportError:
        return feature_count_or_none(layer)
    try:
        return exact_feature_count(layer)
    except (RuntimeError, AttributeError):
        return None


_MAIN_NETWORK_MANAGER = None


def capture_network_manager():
    """Capture the main NAM independently of Processing, without network I/O."""
    global _MAIN_NETWORK_MANAGER
    from qgis.PyQt.QtCore import QCoreApplication, QThread
    from qgis.core import QgsNetworkAccessManager
    application = QCoreApplication.instance()
    if application is not None and QThread.currentThread() == application.thread():
        _MAIN_NETWORK_MANAGER = QgsNetworkAccessManager.instance()


def main_network_manager():
    """Return the owner-thread NAM captured before tasks were scheduled."""
    return _MAIN_NETWORK_MANAGER
