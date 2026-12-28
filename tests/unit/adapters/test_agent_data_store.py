"""The store of the agent's data: files of the project in the temporary folder of QGIS, bounded, owned, emptied."""
import importlib.util
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


def load_store():
    path = Path(__file__).resolve().parents[3] / "adapters/agent/data_store.py"
    spec = importlib.util.spec_from_file_location("agent_data_store_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def storage(monkeypatch, tmp_path):
    """The module, with the temporary folder of QGIS in ``tmp_path / "qgis_tmp"`` and room to spare on the disk."""
    module = load_store()
    base = tmp_path / "qgis_tmp"
    base.mkdir()
    monkeypatch.setattr(module, "_temp_base", lambda: str(base).replace("\\", "/"))
    monkeypatch.setattr(module.shutil, "disk_usage", lambda path: SimpleNamespace(free=10 * module.MIN_FREE_BYTES))
    return module, base


def files(base):
    return sorted(str(path.relative_to(base)).replace("\\", "/") for path in base.rglob("*") if path.is_file())


def test_files_go_in_a_folder_of_the_project_under_the_temporary_folder_of_qgis(storage):
    module, base = storage
    store = module.AgentDataStore()
    path = store.new_path("roads.gpkg")
    assert path.startswith(str(base).replace("\\", "/") + "/" + module.FOLDER_PREFIX)
    assert Path(path).parent.is_dir() and not Path(path).exists()  # its own folder, nothing written yet
    assert module.is_managed(path) and module.managed_path(path + "|layername=roads") == path
    assert not module.is_managed(str(base / "roads.gpkg"))
    other = module.AgentDataStore()
    assert other.root != store.root and module.is_managed(other.new_path("a.tif"))


def test_nothing_is_made_before_the_first_file(storage):
    module, base = storage
    module.AgentDataStore().close()
    assert list(base.iterdir()) == []


def test_budget_is_shared_between_downloads_and_refuses_before_the_next_chunk(storage):
    module, _ = storage
    store = module.AgentDataStore(limit=10)
    first, second = store.new_path("one.geojson"), store.new_path("two.geojson")
    with store.writer(first) as write:
        write(b"123456")
    with store.writer(second) as write:
        write(b"789")
        with pytest.raises(ValueError, match="temporary folder of QGIS"):
            write(b"01")
    assert Path(second).read_bytes() == b"789"
    with pytest.raises(ValueError, match="temporary folder of QGIS"):
        store.new_path("large.tif", expected_bytes=2)


def test_a_disk_nearly_full_refuses_the_next_chunk(storage, monkeypatch):
    module, _ = storage
    store = module.AgentDataStore()
    path = store.new_path("answer.osm")
    free = [module.MIN_FREE_BYTES + 5]
    monkeypatch.setattr(module.shutil, "disk_usage", lambda folder: SimpleNamespace(free=free[0]))
    with store.writer(path) as write:
        write(b"12345")
        free[0] = module.MIN_FREE_BYTES + 3
        with pytest.raises(ValueError, match="would have less than"):
            write(b"6789")
    assert Path(path).read_bytes() == b"12345"


def test_a_write_the_disk_refuses_is_said_as_such(storage):
    module, _ = storage
    store = module.AgentDataStore()
    path = store.new_path("answer.osm")

    class Full:
        def write(self, chunk):
            raise OSError(28, "No space left on device")

        def close(self):
            pass
    original = module.open if hasattr(module, "open") else open
    module.open = lambda *args, **kwargs: Full()
    try:
        with store.writer(path) as write:
            with pytest.raises(ValueError, match="disk full"):
                write(b"data")
    finally:
        module.open = original


def test_closing_a_project_aborts_a_stream_without_deleting_its_live_handle(storage):
    module, base = storage
    store = module.AgentDataStore()
    path = store.new_path("answer.osm")
    with store.writer(path) as write:
        write(b"data")
        store.close()
        assert Path(path).exists()
        with pytest.raises(ValueError, match="project was closed"):
            write(b"more")
    assert not Path(store.root).exists() and files(base) == []
    with pytest.raises(ValueError, match="project was closed"):
        store.new_path("late.tif")


def test_native_writer_is_refused_before_it_starts_when_no_container_fits(storage):
    module, _ = storage
    store = module.AgentDataStore(limit=1)
    path = store.new_path('output.gpkg')
    with pytest.raises(ValueError, match='temporary folder of QGIS'):
        with store.native_outputs([path], SimpleNamespace(cancel=lambda: None)):
            pytest.fail('native writer must not start')
    assert store._writers == 0


def test_native_result_over_budget_is_discarded_with_sidecars_but_not_its_inputs(storage):
    module, base = storage
    store = module.AgentDataStore(limit=module.NATIVE_OUTPUT_RESERVE + 10)
    source, output = store.new_path('input.geojson'), store.new_path('result.gpkg')
    with store.writer(source) as write:
        write(b'input')
    with pytest.raises(ValueError, match='temporary folder of QGIS'):
        with store.native_outputs([output], SimpleNamespace(cancel=lambda: None)):
            Path(output).write_bytes(b'x' * store.limit)
            Path(output + '-journal').write_bytes(b'sidecar')
    assert not Path(output).parent.exists() and Path(source).read_bytes() == b'input'
    assert store._writers == 0


def test_native_overrun_requests_cancellation_while_the_writer_is_running(storage):
    module, _ = storage
    store = module.AgentDataStore(limit=module.NATIVE_OUTPUT_RESERVE)
    path = store.new_path('output.tif')
    canceled = threading.Event()
    with pytest.raises(ValueError, match='temporary folder of QGIS'):
        with store.native_outputs([path], SimpleNamespace(cancel=canceled.set), interval=.001):
            Path(path).write_bytes(b'x' * (store.limit + 1))
            assert canceled.wait(2), 'the running writer must receive cancellation'
            raise ValueError('stopped')  # the budget error must explain this cancellation
    assert not Path(path).exists()


def test_project_close_keeps_native_handles_alive_until_the_writer_has_finished(storage):
    module, _ = storage
    store = module.AgentDataStore()
    path = store.new_path('output.gpkg')
    with pytest.raises(ValueError, match='project was closed'):
        with store.native_outputs([path], SimpleNamespace(cancel=lambda: None)):
            Path(path).write_bytes(b'written')
            store.close()
            assert Path(path).exists()
    assert not Path(store.root).exists() and store._writers == 0


def test_native_guard_never_discards_an_existing_asset(storage):
    module, _ = storage
    store = module.AgentDataStore()
    path = store.new_path('input.gpkg')
    with store.writer(path) as write:
        write(b'old data')
    with pytest.raises(ValueError, match='fresh managed asset'):
        with store.native_outputs([path], SimpleNamespace(cancel=lambda: None)):
            pytest.fail('an existing asset is not a destination')
    assert Path(path).read_bytes() == b'old data'


def test_an_output_of_another_project_is_refused(storage):
    module, _ = storage
    mine, other = module.AgentDataStore(), module.AgentDataStore()
    path = other.new_path('output.gpkg')
    with pytest.raises(ValueError, match='another project'):
        with mine.native_outputs([path], SimpleNamespace(cancel=lambda: None)):
            pytest.fail('the output of another project is not written by this one')


def test_a_project_has_one_store_and_its_store_holds_it(storage):
    """2026-12-28: nothing kept the object ``QgsProject.instance()`` gave (the handler of ``cleared`` does not count
    for PyQt); the next call gave another one, the same project had a second store, and the output of an algorithm was
    refused as of another project (check_trade_skills.py in QGIS 4.4, without the plugin, which keeps one)."""
    module, _base = storage

    class Signal:
        def __init__(self):
            self.slots = []

        def connect(self, slot):
            self.slots.append(slot)

        def disconnect(self, slot):
            self.slots.remove(slot)

    class Project:
        def __init__(self):
            self.cleared = Signal()

        def mapLayers(self):
            return {}

    project = Project()
    store = module.store_for(project)
    assert store.project is project
    assert module.store_for(project) is store
    path = store.new_path("near.gpkg")
    with module.store_for(project).native_outputs([path], SimpleNamespace(cancel=lambda: None)):
        pass
    project.cleared.slots[0]()  # the project is emptied: its store goes, and lets go of it
    assert store.project is None and not project.cleared.slots
    assert module.store_for(project) is not store


def test_discard_removes_only_its_asset_and_sidecars(storage, tmp_path):
    module, base = storage
    store = module.AgentDataStore()
    first, second = store.new_path("same.gpkg"), store.new_path("same.gpkg")
    for path in (first, first + "-journal", second):
        Path(path).write_bytes(b"data")
    module.discard(first)
    assert not Path(first).parent.exists() and Path(second).exists()
    user = tmp_path / "my_project"
    user.mkdir()
    (user / "layer.gpkg").write_bytes(b"user data")
    module.discard(str(user / "layer.gpkg"))
    module.discard(store.root)  # the folder of the store is not an asset
    assert (user / "layer.gpkg").read_bytes() == b"user data" and Path(second).exists()


def test_a_file_still_held_is_left_without_an_error(storage, monkeypatch):
    """Windows refuses to remove a file another program holds open: the rest goes, the close raises nothing."""
    module, _ = storage
    store = module.AgentDataStore()
    held, free = store.new_path("held.gpkg"), store.new_path("free.tif")
    Path(held).write_bytes(b"held")
    Path(free).write_bytes(b"free")
    unlink = os.unlink

    def refuse(path, *args, **kwargs):
        if str(path).replace("\\", "/").endswith("held.gpkg"):
            raise PermissionError(13, "The process cannot access the file because it is being used")
        unlink(path, *args, **kwargs)
    monkeypatch.setattr(module.os, "unlink", refuse)
    store.close()
    assert Path(held).exists() and not Path(free).exists()


def test_zip_members_and_provider_options_resolve_to_the_original_asset(storage):
    module, _ = storage
    store = module.AgentDataStore()
    archive = store.new_path("archive.zip")
    source = "/vsizip/" + archive + "/roads.shp|subset=id > 1"
    assert module.managed_path(source) == archive
    assert module.managed_path("/home/user/layer.gpkg|layername=x") == ""
    assert module.managed_path(archive.replace("/", "\\") + "|layername=x") == archive  # a Windows path too


def test_paths_with_spaces_and_accents(storage, monkeypatch, tmp_path):
    """A Windows profile: C:/Users/Hélène Dupont/AppData/Local/Temp."""
    module, _ = storage
    base = tmp_path / "Hélène Dupont" / "Temp"
    base.mkdir(parents=True)
    monkeypatch.setattr(module, "_temp_base", lambda: str(base).replace("\\", "/"))
    store = module.AgentDataStore()
    path = store.new_path("bâtiments.gpkg")
    with store.writer(path) as write:
        write(b"data")
    assert module.is_managed(path) and module.managed_path(path + "|layername=bâtiments") == path
    store.close()
    assert not Path(path).exists()


def test_asset_names_cannot_choose_a_disk_location(storage):
    module, _ = storage
    store = module.AgentDataStore()
    path = store.new_path("../../folder\\roads.geojson")
    assert path.startswith(store.root + "/") and path.endswith("/roads.geojson")


def test_dataset_and_sidecars_share_the_project_folder_without_overwriting_files(storage, tmp_path):
    module, _ = storage
    existing = tmp_path / "roads.dbf"
    existing.write_bytes(b"user data")
    names = ["roads.shp", "roads.shx", "roads.dbf", "roads.shp.xml"]
    reserved = set()
    first = module._asset_destinations(names, "roads.shp", str(tmp_path), reserved)
    second = module._asset_destinations(names, "roads.shp", str(tmp_path), reserved)
    assert {Path(path).parent for path in first.values()} == {tmp_path}
    assert [Path(first[name]).name for name in names] == ["roads_2.shp", "roads_2.shx", "roads_2.dbf", "roads_2.shp.xml"]
    assert [Path(second[name]).name for name in names] == ["roads_3.shp", "roads_3.shx", "roads_3.dbf", "roads_3.shp.xml"]
    assert existing.read_bytes() == b"user data"


def test_incomplete_copy_removes_only_its_new_file(storage, tmp_path, monkeypatch):
    module, _ = storage
    store = module.AgentDataStore()
    source = store.new_path("roads.geojson")
    with store.writer(source) as write:
        write(b"complete data")
    destination = tmp_path / "roads.geojson"
    monkeypatch.setattr(module, "size", lambda path: 100)
    with pytest.raises(ValueError, match="incomplete"):
        module._copy_file(source, str(destination))
    assert not destination.exists()


def test_exclusive_copy_never_removes_an_existing_user_file(storage, tmp_path):
    module, _ = storage
    store = module.AgentDataStore()
    source = store.new_path("roads.geojson")
    with store.writer(source) as write:
        write(b"new data")
    destination = tmp_path / "roads.geojson"
    destination.write_bytes(b"user data")
    with pytest.raises(FileExistsError):
        module._copy_file(source, str(destination))
    assert destination.read_bytes() == b"user data"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-be"])
@pytest.mark.parametrize("tag", ["SourceDataset", "SourceFilename"])
def test_vrt_dependencies_and_portable_rewrites_keep_escaped_paths(storage, tmp_path, encoding, tag):
    module, _ = storage
    store = module.AgentDataStore()
    source = store.new_path("café & terrain.tif")
    vrt = store.new_path("filter.vrt")
    xml = (f'<VRTDataset><{tag} relativeToVRT="0">'
           f'{source.replace("&", "&amp;")}</{tag}></VRTDataset>').encode(encoding)
    Path(vrt).write_bytes(xml)
    assert module._dependencies(vrt) == [source]

    saved = tmp_path / "saved"
    saved.mkdir()
    vrt_path = saved / "filter.vrt"
    vrt_path.write_bytes(xml)
    destination = saved / "sources" / "café & terrain.tif"
    module._rewrite_vrt(str(vrt_path), {source: str(destination)}, vrt)
    node = module.ET.fromstring(vrt_path.read_bytes()).find(tag)
    assert node.text == "sources/café & terrain.tif"
    assert node.get("relativeToVRT") == "1"


def test_a_source_gdal_wrote_relative_to_its_vrt_is_followed_and_rewritten(storage, tmp_path):
    """GDAL writes a source beside its VRT relative to it: saved, it must still be copied and found."""
    module, _ = storage
    store = module.AgentDataStore()
    vrt = store.new_path("clip.vrt")
    source = os.path.dirname(vrt).replace("\\", "/") + "/clip.tif"
    Path(source).write_bytes(b"tif")
    xml = b'<VRTDataset><SourceFilename relativeToVRT="1">clip.tif</SourceFilename></VRTDataset>'
    Path(vrt).write_bytes(xml)
    assert module._dependencies(vrt) == [source]
    saved = tmp_path / "saved.vrt"
    saved.write_bytes(xml)
    module._rewrite_vrt(str(saved), {source: str(tmp_path / "clip_2.tif")}, vrt)
    node = module.ET.fromstring(saved.read_bytes()).find("SourceFilename")
    assert node.text == "clip_2.tif" and node.get("relativeToVRT") == "1"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-be"])
@pytest.mark.parametrize("reader", ["store", "saved"])
@pytest.mark.parametrize("doctype", [
    '<!DOCTYPE VRTDataset>',
    '<!DOCTYPE VRTDataset [<!ENTITY source "expanded">]>',
    '<!DOCTYPE VRTDataset SYSTEM "file:///untrusted-vrt.dtd">',
    '<!DOCTYPE VRTDataset [<!ENTITY source SYSTEM "file:///untrusted-source">]>',
    '<!DOCTYPE VRTDataset [<!ENTITY % external SYSTEM "file:///untrusted-vrt.dtd">%external;]>',
])
def test_vrt_readers_refuse_dtds_before_entities_expand(storage, tmp_path, encoding, reader, doctype):
    module, _ = storage
    xml = (doctype + '<VRTDataset><SourceFilename>&source;</SourceFilename></VRTDataset>').encode(encoding)
    if reader == "store":
        vrt = module.AgentDataStore().new_path("filter.vrt")
        Path(vrt).write_bytes(xml)
        with pytest.raises(ValueError, match="must not contain a DTD"):
            module._dependencies(vrt)
    else:
        vrt_path = tmp_path / "filter.vrt"
        vrt_path.write_bytes(xml)
        with pytest.raises(ValueError, match="must not contain a DTD"):
            module._rewrite_vrt(str(vrt_path), {})
        assert vrt_path.read_bytes() == xml


def test_closing_a_store_nothing_was_written_in_raises_nothing(storage):
    """2026-11-29: a redo only reads the store; removing a folder that does not exist must not raise."""
    module, _ = storage
    module.AgentDataStore().close()


def test_closing_a_store_removes_what_was_written(storage):
    module, base = storage
    store = module.AgentDataStore()
    path = store.new_path("a.geojson", 10)
    with store.writer(path) as write:
        write(b"{}")
    store.close()
    assert files(base) == [] and not Path(store.root).exists()


def test_the_temporary_folder_of_processing_is_used_only_inside_the_system_one(monkeypatch, tmp_path):
    """QGIS takes a layer for temporary by the temporary location of the system: a Processing folder the user moved
    elsewhere is not used."""
    import sys
    import types
    module = load_store()
    system = tmp_path / "system_tmp"
    inside = system / "processing_abc"
    outside = tmp_path / "D_data" / "processing"
    for folder in (inside, outside):
        folder.mkdir(parents=True)
    chosen = [str(inside)]
    core = types.SimpleNamespace(QgsProcessingUtils=types.SimpleNamespace(tempFolder=lambda: chosen[0]))
    qtcore = types.SimpleNamespace(QDir=types.SimpleNamespace(tempPath=lambda: str(system)))
    monkeypatch.setitem(sys.modules, "qgis", types.ModuleType("qgis"))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    monkeypatch.setitem(sys.modules, "qgis.PyQt", types.ModuleType("qgis.PyQt"))
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", qtcore)
    assert module._temp_base() == str(inside).replace("\\", "/")
    chosen[0] = str(outside)
    assert module._temp_base() == str(system).replace("\\", "/") + "/filtermate_agent_data"


def test_a_geopackage_of_one_table_is_opened_by_its_table(monkeypatch):
    """2026-11-29: given the file alone, the dock wrote ST_Intersects("geometry", ...) and kept no feature."""
    import sys
    import types
    module = load_store()
    tables = {"/tmp/a/output.gpkg": ["buffer"], "/tmp/b/two.gpkg": ["roads", "rivers"]}

    def open_(path):
        names = tables.get(path)
        if names is None:
            return None
        return SimpleNamespace(GetLayerCount=lambda: len(names),
                               GetLayer=lambda index: SimpleNamespace(GetName=lambda: names[index]))
    osgeo = types.ModuleType("osgeo")
    osgeo.ogr = SimpleNamespace(Open=open_)
    monkeypatch.setitem(sys.modules, "osgeo", osgeo)
    assert module.vector_source("/tmp/a/output.gpkg") == "/tmp/a/output.gpkg|layername=buffer"
    assert module.vector_source("/tmp/b/two.gpkg") == "/tmp/b/two.gpkg"  # QGIS chooses, as before
    assert module.vector_source("/tmp/a/output.gpkg|layername=x") == "/tmp/a/output.gpkg|layername=x"
    assert module.vector_source("/tmp/c/points.geojson") == "/tmp/c/points.geojson"
    assert module.vector_source("/tmp/missing.gpkg") == "/tmp/missing.gpkg"
