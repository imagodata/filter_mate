# -*- coding: utf-8 -*-
"""Agent geodata belong to the open project: files in a folder of its own, in the temporary folder of QGIS.

The folder is made under ``QgsProcessingUtils.tempFolder()``, where QGIS writes its own temporary outputs: the
Processing setting of the user when they chose one, else a folder of the operating system's that QGIS removes when it
closes. Each project has its own folder, made with its first file and emptied when the project closes; a file another
program still holds (an antivirus, Windows) is left there for QGIS. Being files, these layers are read by every engine
of the plugin as any GeoPackage or GeoTIFF is (2026-11-29: the dock kept no feature of a GeoPackage on GDAL
``/vsimem``, which Python's ``sqlite3`` cannot open), keep their provider and features when the agent's undo removes
and restores them, and live as long as the project, not a conversation or a panel. Nothing is written in the QGIS
profile. Durable copies are only made by persist(), at a destination the user chose, never over an existing dataset.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import uuid
import json
import dataclasses
import xml.etree.ElementTree as ET  # nosec B405 - both VRT readers use _VrtTreeBuilder to reject DTDs
from contextlib import contextmanager
from typing import Dict, List

logger = logging.getLogger("FilterMate.AgentData")
FOLDER_PREFIX = "filtermate-agent-"
# On disk, the bound is the disk: a run that would leave less than MIN_FREE_BYTES free is refused, and one project keeps
# MAX_STORE_BYTES at most (a loop of the model must not fill the disk of the system, where the temporary folder is).
MAX_STORE_BYTES = 20 * 1024 ** 3
MIN_FREE_BYTES = 1024 ** 3
NATIVE_OUTPUT_RESERVE = 128 * 1024  # conservative allowance per output container before a native writer starts
PERSISTENT_PROPERTY = "filtermate/agent/persistent_data"
_STORES = {}
_ROOTS: List[str] = []  # the folder of every store made in this QGIS session, as its sources write it ('/')
_TOO_LARGE = ("the agent's data of this project fill {0} in the temporary folder of QGIS: use a smaller area or "
              "resolution, or save the project and its layers, then close and reopen the saved project")
_DISK_FULL = ("the disk of the temporary folder of QGIS ({0}) would have less than {1} free: free some space, use a "
              "smaller area or resolution, or choose another temporary folder in the Processing options of QGIS")
_NOT_WRITTEN = "the data could not be written in the temporary folder of QGIS (is the disk full?)"


def _temp_base() -> str:
    """Where the stores of this session are made: the temporary folder of QGIS (Processing's, made by QGIS and removed
    when it closes), as long as it is in the temporary location of the system; else a folder of FilterMate's there.

    QGIS takes a layer for temporary (``isTemporary()``: the mark of the layer tree, the warning when the project
    closes) by the temporary location of the system. The Processing options let the user move Processing's folder
    anywhere: the agent's layers then stay in the system's location, removed by the plugin with their projects.
    """
    from qgis.core import QgsProcessingUtils
    from qgis.PyQt.QtCore import QDir
    system = QDir.tempPath().replace("\\", "/").rstrip("/")
    processing = QgsProcessingUtils.tempFolder().replace("\\", "/").rstrip("/")

    def key(path):
        return os.path.normcase(os.path.realpath(path))
    if key(processing).startswith(key(system) + os.sep):
        return processing
    return system + "/filtermate_agent_data"


def _gigabytes(value: int) -> str:
    return f"{value / 1024 ** 3:.3g} GB"


def managed_path(source: str) -> str:
    """The file of a store in an OGR/GDAL source (options after ``|`` left out), a zip archive for one of its members;
    "" for any other source."""
    if not isinstance(source, str):
        return ""
    text = source.replace("\\", "/")
    for root in _ROOTS:
        at = text.find(root + "/")
        if at < 0:
            continue
        path = text[at:].split("|", 1)[0]
        if text.startswith("/vsizip/"):
            match = re.search(r"\.zip(?=/|$)", path, re.IGNORECASE)
            if match:
                path = path[:match.end()]
        return path
    return ""


def is_managed(path: str) -> bool:
    """Whether ``path`` is a file (or a folder) of the store of a project."""
    return bool(path) and managed_path(path) == str(path).replace("\\", "/")


def vector_source(path: str) -> str:
    """``path`` as a vector layer of the agent opens it: a GeoPackage of one table with ``|layername=`` its table.

    2026-11-29: the dock finds the table of a GeoPackage, its R-tree and its geometry column by that name; given the
    file alone (a Processing output) it wrote ``ST_Intersects("geometry", ...)``, a column such a file does not have,
    and kept no feature (``tests/qgis_headless/run_gui_smoke.py``, ``FM_ONLY=agent_temporary``).
    """
    if not isinstance(path, str) or "|" in path or not path.lower().endswith(".gpkg"):
        return path
    try:
        from osgeo import ogr
        dataset = ogr.Open(path)
        names = [dataset.GetLayer(index).GetName() for index in range(dataset.GetLayerCount())] if dataset else []
        dataset = None
    except Exception:  # noqa: BLE001 - GDAL raises with its exceptions on: QGIS opens the file as it can
        return path
    return f"{path}|layername={names[0]}" if len(names) == 1 else path


def exists(path: str) -> bool:
    return os.path.isfile(path)


def size(path: str) -> int:
    return os.path.getsize(path) if os.path.isfile(path) else 0


def _asset_folder(path: str) -> str:
    """The folder of one asset of a store (the dataset and its sidecars), "" when ``path`` is in none."""
    text = managed_path(path)
    for root in _ROOTS:
        if text.startswith(root + "/"):
            first = text[len(root) + 1:].split("/", 1)[0]
            return root + "/" + first if first else ""
    return ""


def discard(path: str) -> None:
    """Discard one managed asset and its sidecars; never remove a user's directory."""
    folder = _asset_folder(path)
    if folder:
        _remove_folder(folder)


def _remove_folder(folder: str) -> None:
    """Remove ``folder`` and what it holds, as far as it can: a file still open elsewhere (Windows refuses to remove
    it, an antivirus may hold a new one) is left, without an error, for QGIS to remove with its temporary folder."""
    if not os.path.isdir(folder):
        return
    left = []
    for parent, folders, files in os.walk(folder, topdown=False):
        for name in files:
            try:
                os.unlink(os.path.join(parent, name))
            except OSError:
                left.append(os.path.join(parent, name))
        for name in folders:
            try:
                os.rmdir(os.path.join(parent, name))
            except OSError:
                pass
    try:
        os.rmdir(folder)
    except OSError:
        pass
    if left:
        logger.info("Agent data: %d file(s) still in use left in %s", len(left), folder)


def _used(folder: str) -> int:
    total = 0
    for parent, _folders, files in os.walk(folder):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(parent, name))
            except OSError:
                pass
    return total


class AgentDataStore:
    def __init__(self, limit: int = MAX_STORE_BYTES, base: str = ""):
        self.root = (base or _temp_base()).replace("\\", "/").rstrip("/") + "/" + FOLDER_PREFIX + uuid.uuid4().hex
        self.project = None  # the project it is the store of, held while it is (``store_for``)
        _ROOTS.append(self.root)
        self.limit = limit
        self.persisted: Dict[str, str] = {}
        self.protected = set()
        self._lock = threading.RLock()
        self._closed = False
        self._writers = 0

    def new_path(self, name: str, expected_bytes: int = 0) -> str:
        """A new file of the store, in a new folder of its own (its sidecars go with it); nothing is written yet."""
        with self._lock:
            if self._closed:
                raise ValueError("the project was closed")
            self.check_capacity(expected_bytes)
            folder = self.root + "/" + uuid.uuid4().hex
            try:
                os.makedirs(folder, 0o700)
            except OSError:
                raise ValueError(_NOT_WRITTEN) from None
            # A tool supplies a file name, never a location from the model.
            name = re.sub(r"[^\w. -]", "_", os.path.basename(name.replace("\\", "/")))
            return folder + "/" + (name.strip(". ") or "layer")

    def check_capacity(self, extra: int = 0) -> None:
        extra = max(0, extra)
        if _used(self.root) + extra > self.limit:
            raise ValueError(_TOO_LARGE.format(_gigabytes(self.limit)))
        place = self.root if os.path.isdir(self.root) else os.path.dirname(self.root)
        try:
            free = shutil.disk_usage(place).free
        except OSError:
            return  # the folder of QGIS is not there yet: the write itself says what is wrong
        if free - extra < MIN_FREE_BYTES:
            raise ValueError(_DISK_FULL.format(os.path.dirname(self.root), _gigabytes(MIN_FREE_BYTES)))

    @contextmanager
    def native_outputs(self, paths, feedback, interval=0.05):
        """Guard native GDAL/OGR output files, which do not pass through ``writer``.

        Cancellation is cooperative: a provider may allocate between checks or ignore cancellation.
        Always reject an over-budget result before adding its layers. Own only fresh managed assets;
        their files and sidecars are removed on failure, while pre-existing inputs and undo data stay.
        A lease also keeps project-close cleanup from unlinking a live native writer's files.
        """
        owned = list(dict.fromkeys(path for path in paths if is_managed(path)))
        if not owned:
            yield
            return
        for path in owned:
            if not path.startswith(self.root + '/'):
                raise ValueError('an output belongs to another project')
            folder = os.path.dirname(path)
            if os.path.isdir(folder) and os.listdir(folder):
                raise ValueError('a native output must use a fresh managed asset')
        stopped = threading.Event()
        errors = []

        def check():
            with self._lock:
                if self._closed:
                    raise ValueError('the project was closed')
                self.check_capacity()

        def watch():
            while not stopped.wait(interval):
                try:
                    check()
                except Exception as exc:
                    errors.append(exc)
                    # Native feedback marshals this request to its owning GUI thread.
                    getattr(feedback, 'request_cancel', feedback.cancel)()
                    return

        monitor = threading.Thread(target=watch, name='FilterMateNativeBudget', daemon=True)
        success = False
        with self._lock:
            if self._closed:
                raise ValueError('the project was closed')
            self._writers += 1
        try:
            self.check_capacity(NATIVE_OUTPUT_RESERVE * len(owned))
            monitor.start()
            failure = None
            try:
                yield
            except Exception as exc:
                failure = exc
            finally:
                stopped.set()
                monitor.join()
            if errors:
                raise ValueError(str(errors[0]))
            if failure is not None:
                raise failure
            check()
            success = True
        finally:
            if not success:
                for path in owned:
                    discard(path)
            with self._lock:
                self._writers -= 1
                if self._closed and not self._writers:
                    _remove_folder(self.root)

    @contextmanager
    def writer(self, path: str):
        """A bounded streaming sink, also safe when the project closes during an HTTP request."""
        with self._lock:
            if self._closed:
                raise ValueError("the project was closed")
            try:
                handle = open(path, "wb")
            except OSError:
                raise ValueError(_NOT_WRITTEN) from None
            self._writers += 1
        try:
            def write(chunk: bytes):
                with self._lock:
                    if self._closed:
                        raise ValueError("the project was closed")
                    self.check_capacity(len(chunk))
                    try:
                        handle.write(chunk)
                        handle.flush()  # what is on disk is what the budget counts
                    except OSError:
                        raise ValueError(_NOT_WRITTEN) from None
            yield write
        finally:
            try:
                handle.close()
            except OSError:  # the last bytes could not go to a full disk: the reader of the file finds it short
                logger.warning("Agent data: %s could not be closed", path, exc_info=True)
            with self._lock:
                self._writers -= 1
                if self._closed and not self._writers:
                    _remove_folder(self.root)

    def close(self):
        with self._lock:
            self._closed = True
            if not self._writers:
                _remove_folder(self.root)

    def resolve(self, source: str) -> str:
        path = managed_path(source)
        saved = self.persisted.get(path)
        if not saved or not os.path.isfile(saved):
            return source
        return source.replace("\\", "/").replace(path, saved.replace('\\', '/'), 1)


def store_for(project=None) -> AgentDataStore:
    from qgis.core import QgsProject
    project = project if project is not None else QgsProject.instance()
    key = id(project)
    if key not in _STORES:
        store = AgentDataStore()
        # Held with its store. 2026-12-28: the handler below does not keep the object ``QgsProject.instance()`` gave
        # (PyQt lets go of such a pair once nothing else holds it); without the plugin, which keeps one, the next call
        # gave another object, the same project had a second store, and the output of an algorithm made in the first
        # was refused as « of another project » (check_trade_skills.py in QGIS 4.4).
        store.project = project
        for layer in project.mapLayers().values():
            if layer.customProperty(PERSISTENT_PROPERTY) is True:
                store.protected.add(layer.source().split('|', 1)[0])
        _STORES[key] = store

        def cleared():
            _STORES.pop(key, None)
            store.close()
            store.project = None
            try:
                project.cleared.disconnect(cleared)
            except (TypeError, RuntimeError):
                pass
        project.cleared.connect(cleared)
    return _STORES[key]


def new_path(name: str, expected_bytes: int = 0, project=None) -> str:
    return store_for(project).new_path(name, expected_bytes)


def read_bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as stream:
            return stream.read()
    except OSError:
        raise ValueError("the data in the temporary folder of QGIS could not be read") from None


def pending_layers(project=None):
    from qgis.core import QgsProject
    project = project if project is not None else QgsProject.instance()
    return [layer for layer in project.mapLayers().values() if _layer_sources(layer)]


def _layer_sources(layer):
    sources = [layer.source()]
    raw = layer.customProperty('filtermate/derived')
    if isinstance(raw, str) and raw:
        try:
            state = json.loads(raw)
            sources.extend(state.get(key, '') for key in ('original_source', 'enriched_source'))
        except (ValueError, AttributeError):
            pass
    return [source for source in sources if managed_path(source)]


class _VrtTreeBuilder(ET.TreeBuilder):
    """VRTs need no DTD: reject it before an entity can be expanded, in any XML encoding."""

    def doctype(self, name, pubid, system):
        raise ValueError("VRT documents must not contain a DTD")


def _vrt_source(node, vrt_path):
    """The managed file a source of a VRT names, "" for any other: GDAL writes a source beside or below the VRT
    relative to it (``relativeToVRT="1"``)."""
    text = (node.text or "").strip()
    if not text:
        return ""
    if node.get("relativeToVRT") == "1" and not text.startswith("/vsi"):
        text = os.path.dirname(vrt_path).replace("\\", "/") + "/" + text
        text = os.path.normpath(text).replace("\\", "/")
    return managed_path(text)


def _dependencies(path):
    if path.lower().endswith('.vrt'):
        parser = ET.XMLParser(target=_VrtTreeBuilder())  # nosec B314 - custom target rejects DTDs and entity declarations
        document = ET.fromstring(read_bytes(path), parser=parser)  # nosec B314 - parser rejects all DTDs
        return [_vrt_source(node, path) for node in document.iter()
                if node.tag in ('SourceDataset', 'SourceFilename') and _vrt_source(node, path)]
    return []


def _rewrite_vrt(path, copied, origin=""):
    """The sources of the VRT copied at ``path`` (from ``origin``) made relative to it, where they were copied."""
    parser = ET.XMLParser(target=_VrtTreeBuilder())  # nosec B314 - custom target rejects DTDs and entity declarations
    document = ET.parse(path, parser=parser)  # nosec B314 - parser rejects all DTDs
    for node in document.iter():
        if node.tag not in ('SourceDataset', 'SourceFilename'):
            continue
        source = _vrt_source(node, origin or path)
        if source in copied:
            member = (node.text or "").strip()
            member = member[member.find(source) + len(source):] if node.get("relativeToVRT") != "1" and source in member \
                else ""
            node.text = os.path.relpath(copied[source], os.path.dirname(path)).replace('\\', '/') + member
            node.set('relativeToVRT', '1')
    document.write(path, encoding='utf-8', xml_declaration=True)


def _copy_file(source: str, destination: str):
    """Copy a file of the store to its chosen destination, never over an existing file."""
    created = False
    try:
        with open(source, "rb") as stream, open(destination, "xb") as out:
            created = True
            shutil.copyfileobj(stream, out, 1024 * 1024)
        if os.path.getsize(destination) != size(source):
            raise ValueError("the saved data are incomplete; the layers stay in the temporary folder of QGIS")
    except Exception:
        if created:
            os.unlink(destination)
        raise


def _asset_destinations(names, primary, folder, reserved):
    """Keep a dataset and its sidecars together, suffixing the whole group on a name collision."""
    stem = os.path.splitext(primary)[0]
    number = 1
    while True:
        suffix = "" if number == 1 else f"_{number}"
        destinations = {}
        for name in names:
            if name == stem or name.casefold().startswith((stem.casefold() + ".", stem.casefold() + "-")):
                renamed = name[:len(stem)] + suffix + name[len(stem):]
            else:
                base, extension = os.path.splitext(name)
                renamed = base + suffix + extension
            destinations[name] = os.path.join(folder, renamed)
        keys = {os.path.normcase(path) for path in destinations.values()}
        if len(keys) != len(destinations):
            raise ValueError("the dataset has conflicting filenames on this filesystem")
        if not keys.intersection(reserved) and not any(os.path.lexists(path) for path in destinations.values()):
            reserved.update(keys)
            return destinations
        number += 1


def _durable(source: str, copied: Dict[str, str]) -> str:
    """``source`` reading the copy of its managed file, when it was copied."""
    path = managed_path(source)
    if not path or path not in copied:
        return source
    return source.replace("\\", "/").replace(path, copied[path].replace("\\", "/"), 1)


def persist(project, project_path: str, *, write_project: bool = True) -> str:
    """Save complete sources (not just filtered features), then rebind the existing layer objects.

    Datasets and sidecars go directly beside the chosen project. Existing names get a numeric suffix. A failure
    restores the sources and removes only the new files. The temporary files stay for undo/redo until the project
    closes.
    """
    from qgis.core import QgsDataProvider, QgsReadWriteContext
    from qgis.PyQt.QtXml import QDomDocument
    from .source_metadata import relocate_source_binding
    project_path = os.path.abspath(project_path)
    if not project_path.lower().endswith((".qgz", ".qgs")):
        raise ValueError("choose a QGIS project file (.qgz or .qgs)")
    parent = os.path.dirname(project_path)
    from ...filtermate_api.export_root import assert_export_destination
    assert_export_destination(parent)
    if not os.path.isdir(parent):
        raise ValueError("the chosen project folder does not exist")
    layers = pending_layers(project)
    if any(getattr(layer, "isEditable", lambda: False)() for layer in layers):
        raise ValueError("save or discard the layer edits before saving the project and its data")
    store = store_for(project)
    snapshots, copied, created, groups = [], {}, [], {}
    reserved = {os.path.normcase(project_path)}
    old_name, old_dirty = project.fileName(), project.isDirty()
    old_paths = project.filePathStorage()
    try:
        # The folder of an asset also holds its sidecars and the members of multi-file formats.
        pending = [managed_path(source) for layer in layers for source in _layer_sources(layer)]
        while pending:
            path = pending.pop()
            if path in copied:
                continue
            pending.extend(_dependencies(path))
            source_folder = path.rsplit("/", 1)[0]
            primary = path.rsplit("/", 1)[-1]
            if source_folder not in groups:
                names = sorted(name for name in os.listdir(source_folder)
                               if os.path.isfile(source_folder + "/" + name))
                destinations = _asset_destinations(names, primary, parent, reserved)
                for name, target in destinations.items():
                    _copy_file(source_folder + "/" + name, target)
                    created.append(target)
                groups[source_folder] = destinations
            copied[path] = groups[source_folder][primary]
        for path, target in copied.items():
            if path.lower().endswith('.vrt'):
                _rewrite_vrt(target, copied, path)
        context = QgsReadWriteContext()
        for layer in layers:
            document = QDomDocument()
            element = document.createElement("maplayer")
            document.appendChild(element)
            layer.writeLayerXml(element, document, context)
            selection = layer.selectedFeatureIds() if hasattr(layer, 'selectedFeatureIds') else None
            from ..qgis.coverage_layers.snapshots import registry
            derived = registry().get(layer.id())
            snapshots.append((layer, document, selection, derived))
            source = layer.source()
            durable_source = _durable(source, copied)
            layer.setDataSource(durable_source, layer.name(), layer.providerType(),
                                QgsDataProvider.ProviderOptions(), False)
            if not layer.isValid():
                raise ValueError("a saved layer could not be opened; the layers stay in the temporary folder of QGIS")
            # Restore the full layer state with just its datasource changed: styles, joins, subset, forms,
            # layer id, metadata, named styles and custom properties all survive the provider change.
            replacement = document.cloneNode(True).toDocument()
            node = replacement.documentElement().firstChildElement("datasource")
            if not node.isNull():
                while not node.firstChild().isNull():
                    node.removeChild(node.firstChild())
                node.appendChild(replacement.createTextNode(durable_source))
            if not layer.readLayerXml(replacement.documentElement(), context) or not layer.isValid():
                raise ValueError("a saved layer could not be restored; the layers stay in the temporary folder of QGIS")
            if selection is not None:
                layer.selectByIds(selection)
            original_sources = ()
            if derived is not None:
                updated = dataclasses.replace(
                    derived, source=durable_source, original_source=_durable(derived.original_source, copied),
                    enriched_source=_durable(derived.enriched_source, copied))
                registry().record(updated, layer)
                if derived.source == source:
                    original_sources = (derived.base_source, updated.base_source)
            if durable_source != source or original_sources:
                relocate_source_binding(layer, source, project_path, original_sources=original_sources)
            layer.setCustomProperty(PERSISTENT_PROPERTY, True)
            # A local copy must open as a durable local layer even without FilterMate installed.
            from ...filtermate_core.domain.stream_copy import PROPERTY, LocalCopy
            record = LocalCopy.from_json(layer.customProperty(PROPERTY))
            if record is not None:
                layer.setCustomProperty(PROPERTY, record.with_path(copied.get(record.path, record.path)).to_json())
        if write_project:
            from qgis.core import Qgis
            project.setFileName(project_path)
            project.setFilePathStorage(Qgis.FilePathType.Relative)
            if not project.write():
                raise ValueError("the project could not be saved; the layers stay in the temporary folder of QGIS")
        store.persisted.update(copied)
        store.protected.update(copied.values())
        return parent if copied else ""
    except Exception:
        for layer, document, selection, derived in reversed(snapshots):
            layer.readLayerXml(document.documentElement(), QgsReadWriteContext())
            if derived is not None:
                registry().record(derived, layer)
            if selection is not None:
                layer.selectByIds(selection)
        project.setFileName(old_name)
        project.setFilePathStorage(old_paths)
        project.setDirty(old_dirty)
        for path in reversed(created):
            try:
                os.unlink(path)
            except OSError:
                logger.warning("A newly saved dataset could not be removed: %s", path, exc_info=True)
        raise
