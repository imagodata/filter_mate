"""Agent geodata: files of the temporary folder of QGIS until a chosen save, durable/portable data afterwards.

docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e TMPDIR=/tmp/system -e FM_DURABLE_DIR=/tmp \
    qgis/qgis:ltr bash -c 'mkdir -p /tmp/system && python3 /src/tests/qgis_headless/check_agent_data_store.py'
"""
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
import types
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
package = types.ModuleType("filter_mate")
package.__path__ = [os.environ.get("FM_REPO", "/src")]
sys.modules["filter_mate"] = package

from qgis.core import (QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer, QgsGeometry,
                       QgsCoordinateReferenceSystem, QgsProcessingUtils)
from osgeo import gdal

app = QgsApplication([], False)
app.initQgis()
# Saved projects go in FM_DURABLE_DIR when set (outside TMPDIR): QGIS takes any file of the temporary location of the
# system for a temporary one, so a project saved there would read temporary layers still.
work = tempfile.mkdtemp(prefix="fm-data-store-check-", dir=os.environ.get("FM_DURABLE_DIR") or None)
os.environ["FILTERMATE_LOG_DIR"] = os.path.join(work, "logs")


def durable(layer, path):
    """Not temporary for QGIS, unless ``path`` is itself in the temporary location of the system."""
    from qgis.PyQt.QtCore import QDir
    inside = os.path.realpath(path).startswith(os.path.realpath(QDir.tempPath()) + os.sep)
    return inside or not layer.isTemporary()


def check(label, condition):
    assert condition, label
    print("PASS " + label, flush=True)


def main():
    from filter_mate.adapters.agent import data_store, processing_trace, source_metadata
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import project_control, processing_tools
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.open_data import RemoteFile

    sys.path.append("/usr/share/qgis/python/plugins")
    from processing.core.Processing import Processing
    Processing.initialize()
    project = QgsProject.instance()
    profile = Path(QgsApplication.qgisSettingsDirPath()) / "filtermate" / "open_data"
    old_profile = set(profile.rglob("*")) if profile.exists() else set()
    cache_folder = Path(QgsApplication.qgisSettingsDirPath()) / 'filtermate' / 'cache'
    processing_folder = Path(QgsProcessingUtils.tempFolder())
    cache_before, processing_before = set(cache_folder.rglob('*')), set(processing_folder.rglob('*'))
    data = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, i]},
         "properties": {"value": i}} for i in (1, 2, 3)]}).encode()

    def fetch(url, **kwargs):
        kwargs["sink"](data[:40])
        kwargs["sink"](data[40:])
        return SimpleNamespace(status=200, headers={"content-type": "application/geo+json"})

    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("add", "add_layer", {}))
    with patch.object(project_control, "_probe", return_value=("https://cdn.example.org/path-secret/data.geojson?key=query-secret",
                      RemoteFile("data.geojson", False, len(data)))), \
            patch.object(project_control, "resolved_problem", return_value=""), \
            patch.object(project_control, "fetch", side_effect=fetch), \
            patch("tempfile.mkdtemp", side_effect=AssertionError("no temporary directory for agent data")):
        answer = project_control.add_layer("https://example.org/data.geojson", "Downloaded")
    recorder.after_call()
    effects = recorder.finish()
    layer = project.mapLayer(answer["layer_id"])
    virtual_source = layer.source()
    layer_id = layer.id()
    root = Path(data_store.store_for(project).root)
    check("whole-file downloads are files of the project's store in the temporary folder of QGIS, not of the profile",
          data_store.is_managed(virtual_source) and layer.featureCount() == 3 and os.path.isfile(virtual_source)
          and root.parent == processing_folder and layer.isTemporary()
          and (set(profile.rglob("*")) if profile.exists() else set()) == old_profile)
    origin, = source_metadata.sources_of(layer)
    check("a directly acquired file records its serving host and access without carrying credentials",
          origin["title"] == "Downloaded" and origin["file_access"] == "download" and origin["format"] == "geojson"
          and origin["page"] == "https://cdn.example.org/" and origin["service"] == "https_file"
          and origin["accessed"].endswith("+00:00") and "secret" not in repr(origin)
          and not origin.get("metadata", {}).get("licence"))
    apply_effects(effects, undo=True)
    check("undo removes the layer while its data remain available", project.mapLayer(layer_id) is None
          and os.path.isfile(virtual_source))
    apply_effects(effects, undo=False)
    layer = project.mapLayer(layer_id)
    check("redo restores all features from memory", layer is not None and layer.featureCount() == 3)
    layer.setSubsetString('"value" > 1')
    layer.selectByIds([next(layer.getFeatures()).id()])
    layer.renderer().symbol().setColor(__import__('qgis.PyQt.QtGui', fromlist=['QColor']).QColor('#e34234'))
    layer.setCustomProperty("test-property", "kept")
    selected, color = layer.selectedFeatureIds(), layer.renderer().symbol().color().name()
    buffered = processing_tools.run_algorithm("native:buffer", {"INPUT": layer_id, "DISTANCE": 0.1}, record_trace=True)
    buffer_layer = project.mapLayer(buffered["layers"][0]["layer_id"])
    buffer_id = buffer_layer.id()
    check("native Processing outputs are GeoPackages of the store, opened by their table", buffer_layer.isValid()
          and bool(data_store.managed_path(buffer_layer.source())) and '|layername=' in buffer_layer.source()
          and buffer_layer.isTemporary() and buffer_layer.featureCount() == 2)
    buffer_layer.setSubsetString('"value" = 3')
    check("filtered GeoPackages of the store report exact counts", project_control._summary(buffer_layer)["feature_count"] == 1)

    path = data_store.new_path("raster.tif", expected_bytes=400)
    dataset = gdal.GetDriverByName("GTiff").Create(path, 10, 10, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform([0, 1, 0, 10, 0, -1])
    dataset.SetProjection("EPSG:4326")
    dataset.GetRasterBand(1).Fill(42)
    dataset = None
    raster = QgsRasterLayer(path, "Raster", "gdal")
    project.addMapLayer(raster)
    check("raster providers read raw values from the store, temporary for QGIS", raster.isValid() and raster.isTemporary()
          and raster.dataProvider().bandStatistics(1).mean == 42)
    from filter_mate.adapters.public_api import operations
    from filter_mate.adapters.qgis.coverage_layers.snapshots import registry
    clipped = operations.cross_filter_by_geometry(
        QgsGeometry.fromWkt('POLYGON((0 0, 5 0, 5 10, 0 10, 0 0))'),
        QgsCoordinateReferenceSystem('EPSG:4326'), [raster.id()])
    check("spatial filters of downloaded rasters also stay in the store", not clipped.error
          and bool(data_store.managed_path(raster.source())) and raster.source().endswith('.vrt')
          and registry().is_derived(raster.id()))
    check("agent data create no profile cache, and nothing in the Processing folder but their store",
          set(cache_folder.rglob('*')) == cache_before
          and {path for path in processing_folder.rglob('*') if root != path and root not in path.parents}
          == processing_before)

    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as archive:
        archive.writestr("inside.geojson", data)
    zip_path = data_store.new_path("archive.zip")
    with data_store.store_for().writer(zip_path) as write:
        write(zipped.getvalue())
    source = project_control._local_source(zip_path, "vector")
    zip_layer = QgsVectorLayer(source, "Archive", "ogr")
    project.addMapLayer(zip_layer)
    check("zip archives are read in their copy without extraction", zip_layer.isValid() and zip_layer.featureCount() == 3
          and os.listdir(os.path.dirname(zip_path)) == ["archive.zip"])

    store = data_store.store_for(project)
    project_path = os.path.join(work, "chosen", "analysis.qgz")
    os.makedirs(os.path.dirname(project_path))
    existing = Path(project_path).parent / Path(virtual_source).name
    existing.write_text("User data must stay untouched", encoding="utf-8")
    folder = data_store.persist(project, project_path)
    check("explicit save keeps layer objects, ids, styles, filters and properties", project.mapLayer(layer_id) is layer
          and layer.isValid() and layer.featureCount() == 2 and layer.subsetString() == '"value" > 1'
          and layer.renderer().symbol().color().name() == color and layer.customProperty("test-property") == "kept"
          and layer.selectedFeatureIds() == selected
          and os.path.isfile(project_path) and not data_store.pending_layers(project) and durable(layer, project_path))
    layer.setSubsetString("")
    check("saving preserves the complete source, not only filtered features", layer.featureCount() == 3)
    layer.setSubsetString('"value" > 1')
    check("the project and all saved datasets are directly in the same chosen folder",
          Path(folder) == Path(project_path).parent
          and all(Path(value).parent == Path(project_path).parent for value in store.persisted.values()))
    check("a conflicting dataset name gets a suffix without overwriting user data",
          existing.read_text(encoding="utf-8") == "User data must stay untouched"
          and Path(layer.source()) != existing and Path(layer.source()).stem.endswith("_2"))
    original_raster = registry().get(raster.id()).pristine_source
    check("saving a spatially filtered raster also keeps its original full dataset", os.path.isfile(original_raster)
          and gdal.Open(original_raster).RasterXSize == 10
          and not data_store.managed_path(raster.customProperty('filtermate/derived')))
    with open(raster.source(), encoding='utf-8') as stream:
        text = stream.read()
        check("a saved VRT references portable data, nothing of the temporary folder", str(root) not in text
              and data_store.FOLDER_PREFIX not in text)

    apply_effects(effects, undo=True)
    apply_effects(effects, undo=False)
    check("redo after saving uses the durable data source", not data_store.managed_path(project.mapLayer(layer_id).source()))
    # Windows can keep provider files open until QGIS exits. The store attempts cleanup when the project closes.
    with patch.object(data_store, "_remove_folder", wraps=data_store._remove_folder) as clean_store:
        project.clear()
    check("closing the project releases the store and attempts to remove its temporary files",
          store._closed and ((store.root,), {}) in clean_store.call_args_list
          and (os.name == "nt" or not os.path.exists(store.root)))
    destination = os.path.join(work, "moved")
    shutil.copytree(os.path.dirname(project_path), destination)
    check("the saved project reopens after moving its whole folder", project.read(os.path.join(destination, "analysis.qgz"))
          and all(found.isValid() for found in project.mapLayers().values()) and len(project.mapLayers()) == 4)
    restored = project.mapLayer(layer_id)
    check("reopening restores the filter and style", restored.subsetString() == '"value" > 1'
          and restored.featureCount() == 2 and restored.renderer().symbol().color().name() == color)
    from filter_mate.ui.controllers.agent_processing import _export_trace
    restored_buffer = project.mapLayer(buffer_id)
    record = processing_trace.for_layer(restored_buffer)
    json_file, markdown_file = [Path(destination) / name for name in ("run.json", "run.md")]
    with patch("qgis.PyQt.QtWidgets.QFileDialog.getSaveFileName",
               side_effect=[(str(json_file), "JSON (*.json)"), (str(markdown_file), "Markdown (*.md)")]):
        _export_trace(None, record)
        _export_trace(None, record)
    report = json.loads(json_file.read_text(encoding="utf-8"))
    markdown = markdown_file.read_text(encoding="utf-8")
    check("after moving the project, the input layer, output and reports retain the exact acquisition record",
          source_metadata.sources_of(restored) == source_metadata.sources_of(restored_buffer) == report["sources"] == [origin]
          and "https://cdn.example.org/" in markdown and "Licence unknown" in markdown and "Downloaded file" in markdown
          and "secret" not in markdown and "secret" not in json.dumps(report))

    replacement = Path(work) / "replacement" / Path(restored.source().partition("|")[0]).name
    replacement.parent.mkdir()
    changed_data = json.loads(data)
    changed_data["features"] = changed_data["features"][-1:]
    replacement.write_text(json.dumps(changed_data), encoding="utf-8")
    restored.setDataSource(str(replacement), restored.name(), "ogr")
    new_run = processing_tools.run_algorithm("native:buffer", {"INPUT": layer_id, "DISTANCE": 0.1}, record_trace=True)
    new_output = project.mapLayer(new_run["layers"][0]["layer_id"])
    new_report = processing_trace.report_payload(processing_trace.for_layer(new_output))
    check("a replacement file with the same basename cannot inherit the original citation in a new run",
          restored.isValid() and restored.featureCount() == new_output.featureCount() == 1
          and not source_metadata.sources_of(restored) and not new_report.get("sources")
          and processing_trace.report_payload(record)["sources"] == [origin])
    restored_buffer.setDataSource(str(replacement), restored_buffer.name(), "ogr")
    later_run = processing_tools.run_algorithm("native:buffer", {"INPUT": buffer_id, "DISTANCE": 0.1}, record_trace=True)
    later_output = project.mapLayer(later_run["layers"][0]["layer_id"])
    check("a replaced Processing output loses its inherited source without changing the historical report",
          restored_buffer.isValid() and not source_metadata.sources_of(restored_buffer)
          and not processing_trace.for_layer(later_output).get("sources")
          and processing_trace.report_payload(record)["sources"] == [origin])

    from filter_mate.adapters.agent.save_location import suggested_project_path
    check("a saved project's exact location is proposed again",
          suggested_project_path(project) == os.path.normpath(project.fileName()))

    from filter_mate.ui.controllers.agent_data import AgentDataController
    from qgis.PyQt.QtWidgets import QWidget, QMessageBox
    project.clear()
    path = data_store.new_path("native.geojson")
    with data_store.store_for().writer(path) as write:
        write(data)
    layer = QgsVectorLayer(path, "Native Save", "ogr")
    project.addMapLayer(layer)
    native_id = layer.id()
    panel = QWidget()
    ui = AgentDataController(SimpleNamespace(panel=panel, chat_busy=lambda: False))
    native_project = os.path.join(work, "native.qgz")
    native_raster = data_store.new_path('native.tif')
    dataset = gdal.GetDriverByName('GTiff').Create(native_raster, 10, 10, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform([0, 1, 0, 10, 0, -1])
    dataset.SetProjection('EPSG:4326')
    dataset.GetRasterBand(1).Fill(42)
    dataset = None
    clipped_raster = QgsRasterLayer(native_raster, 'Native raster', 'gdal')
    project.addMapLayer(clipped_raster)
    raster_id = clipped_raster.id()
    raster_url = 'https://catalogue.example.org/relief.tif'
    raster_origin = source_metadata.attach_file(clipped_raster, raster_url, raster_url, 'relief.tif', downloaded=True)
    operations.cross_filter_by_geometry(QgsGeometry.fromWkt('POLYGON((0 0, 5 0, 5 10, 0 10, 0 0))'),
                                       clipped_raster.crs(), [clipped_raster.id()])
    check("the spatial filter preserves the original citation of the raster actually clipped",
          source_metadata.sources_of(clipped_raster) == [raster_origin])
    with patch.object(ui, '_ask_to_save', return_value=QMessageBox.StandardButton.Yes):
        check("native QGIS Save offers to keep the downloaded data", project.write(native_project)
              and not data_store.pending_layers(project))
    ui.close()
    project.clear()
    check("native QGIS Save writes the updated data sources into the project XML", project.read(native_project)
          and project.mapLayer(native_id).isValid() and project.mapLayer(native_id).featureCount() == 3
          and os.path.isfile(project.mapLayer(native_id).source()))
    from filter_mate.adapters.qgis.coverage_layers.snapshots import pending_replays
    check("native Save keeps the full raster and a portable spatial filter for replay", len(pending_replays(project)) == 1
          and all(found.isValid() for found in project.mapLayers().values()))
    check("the clipped raster retains its original citation after native Save and reopening",
          source_metadata.sources_of(project.mapLayer(raster_id)) == [raster_origin])

    # A failed export must leave a live memory layer, its original source, and no partial dataset directory.
    project.clear()
    path = data_store.new_path("failure.geojson")
    with data_store.store_for().writer(path) as write:
        write(data)
    layer = QgsVectorLayer(path, "Keep in the store", "ogr")
    project.addMapLayer(layer)
    another_path = data_store.new_path("another.geojson")
    with data_store.store_for().writer(another_path) as write:
        write(data)
    another = QgsVectorLayer(another_path, "Another layer", "ogr")
    project.addMapLayer(another)
    before = set(Path(work).rglob("*"))
    copy_file = data_store._copy_file
    copied = []

    def fail_second_copy(source, destination):
        if copied:
            raise OSError("disk full")
        copy_file(source, destination)
        copied.append(destination)

    with patch.object(data_store, "_copy_file", side_effect=fail_second_copy):
        try:
            data_store.persist(project, os.path.join(work, "failure.qgz"))
        except OSError:
            pass
        else:
            raise AssertionError("the failed copy was reported as saved")
    check("a disk failure leaves data in the store and removes only newly copied files",
          layer.source() == path and layer.featureCount() == 3 and another.source() == another_path
          and another.featureCount() == 3 and copied and set(Path(work).rglob("*")) == before)
    with patch.object(project, "write", return_value=False):
        try:
            data_store.persist(project, os.path.join(work, "failed-project.qgz"))
        except ValueError as exc:
            check("a failed project write is reported", "project could not be saved" in str(exc))
        else:
            raise AssertionError("a failed project write was reported as saved")
    check("a failed project write restores live layer sources and leaves the chosen folder untouched",
          layer.source() == path and layer.featureCount() == 3 and another.source() == another_path
          and another.featureCount() == 3 and set(Path(work).rglob("*")) == before)
    project.clear()
    project.setPresetHomePath(os.path.dirname(project_path))
    project.setTitle("Urumea slope")
    check("a new project proposes its working folder and title without creating anything",
          suggested_project_path(project) == str(Path(project_path).parent / "Urumea slope.qgz")
          and not (Path(project_path).parent / "Urumea slope.qgz").exists())
    print("All agent data storage checks passed", flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    os._exit(1)
os._exit(0)
