# -*- coding: utf-8 -*-
"""Open data in ``adapters.public_api.project_control``: which requests have the address of their server checked.

The module is loaded for real under a synthetic package (its relative imports reach ``core`` and ``adapters``); QGIS
stays mocked by the root conftest, QtNetwork is mocked here, and ``fetch`` and the resolver are stand-ins.
"""
import importlib
import pathlib
import socket
import sys
import types
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_project_control_open_data_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".adapters", _ROOT / "adapters"),
                       (".adapters.agent", _ROOT / "adapters" / "agent"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubbed = "qgis.PyQt.QtNetwork" not in sys.modules
    if stubbed:
        sys.modules["qgis.PyQt.QtNetwork"] = MagicMock()
    try:
        return importlib.import_module(f"{_PKG}.adapters.public_api.project_control")
    finally:
        if stubbed:
            sys.modules.pop("qgis.PyQt.QtNetwork", None)


project_control = _load()


@pytest.fixture(autouse=True)
def layers_added_as_before(monkeypatch):
    """The rule for where a layer goes and how it starts (map_coherence.settle) is checked in a real QGIS
    (tests/qgis_headless/check_agent_map_coherence.py); here the project is a stand-in with no layer tree to read:
    a layer joins it as it did before the rule, a basemap or an image at the end of the tree."""
    def settle(layer, role="", user_file=False):
        from qgis.core import QgsProject
        project = QgsProject.instance()
        if role == "backdrop":
            project.addMapLayer(layer, False)
            project.layerTreeRoot().addLayer(layer)
        else:
            project.addMapLayer(layer)
        return ""
    monkeypatch.setattr(project_control.map_coherence, "settle", settle)


@pytest.fixture
def resolver(monkeypatch):
    """socket.getaddrinfo answering ``resolver.address`` for any name, and recording the names asked."""
    def resolve(host, port, *args, **kwargs):
        resolve.asked.append(host)
        return [(10 if ":" in resolve.address else 2, 1, 6, "", (resolve.address, 0))]
    resolve.asked, resolve.address = [], "93.184.215.14"
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    return resolve


@pytest.fixture
def fetched(monkeypatch):
    """``fetch`` answering an empty JSON list, and recording the URLs asked."""
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return SimpleNamespace(status=200, headers={}, content=b'{"data": [], "features": []}')
    monkeypatch.setattr(project_control, "fetch", fetch)
    return asked


# --- a platform of the list is the user's choice (regression of #429) -----------------------------------------------

@pytest.mark.parametrize("platform, address, base", [
    ("http://localhost:8000", "127.0.0.1", "http://localhost:8000/"),  # a local mirror, as base_url allows it
    ("data.example.org", "10.0.0.7", "https://data.example.org/"),  # a portal seen from the network that hosts it
])
def test_a_platform_the_user_added_is_asked_whatever_its_name_resolves_to(resolver, fetched, platform, address, base):
    resolver.address = address
    found = project_control.search_open_data("communes", platform=platform, extra_domains=f"{platform}:datagouv")
    assert found["count"] == 0 and len(fetched) == 1 and fetched[0].startswith(base)
    assert resolver.asked == []  # the address of a platform of the list is never judged


def test_a_stac_catalog_the_user_added_is_asked_whatever_its_name_resolves_to(resolver, fetched):
    resolver.address = "10.0.0.7"
    found = project_control.search_imagery(bbox=[1.3, 43.5, 1.5, 43.7], platform="stac.example.org",
                                           extra_domains="stac.example.org:stac")
    assert found["count"] == 0 and fetched == ["https://stac.example.org/search"] and resolver.asked == []


def test_an_area_check_rejects_xyz_basemaps_before_querying(resolver, fetched):
    with pytest.raises(ValueError, match="needs a WFS, WMS, WMTS or file catalogue"):
        project_control.search_open_data("communes", platform="osm_tiles", area=[1.0, 45.0, 2.0, 46.0])
    assert not fetched and not resolver.asked


def test_scoped_file_check_rejects_an_unlisted_url_or_wrong_dataset_before_network(monkeypatch, resolver, fetched):
    url = 'https://files.example.org/resource.geojson'
    recorded = {'id': 'communes', 'platform': 'datagouv', 'service': 'datagouv'}
    monkeypatch.setattr(project_control.source_metadata, 'candidate', lambda key: recorded if key == url else None)
    area = [1.0, 45.0, 2.0, 46.0]
    for query, source in [('roads', url), ('communes', url + '?another')]:
        with pytest.raises(ValueError, match="Search the enabled catalogue first"):
            project_control.search_open_data(query, area=area, resource_url=source)
    assert not fetched and not resolver.asked


# --- a link a model gives is checked, each name once per call ------------------------------------------------------

class _Layer:
    class LayerOptions:
        def __init__(self, *_):
            self.loadDefaultStyle = True

    def __init__(self, source, name, provider, options=None):
        self._source = source
        self._name = name
        self._provider = provider
        self.options = options
        self._properties = {}

    def isValid(self):
        return True

    def name(self):
        return self._name

    def source(self):
        return self._source

    def providerType(self):
        return self._provider

    def project(self):
        return None

    def customProperty(self, key, default=""):
        return self._properties.get(key, default)

    def setCustomProperty(self, key, value):
        self._properties[key] = value


@pytest.fixture
def qgis_layers(monkeypatch, tmp_path):
    """Layers that open, a project that takes them, and a store independent of QGIS/GDAL for the DNS test."""
    core = sys.modules["qgis.core"]
    added = []
    monkeypatch.setattr(core, "QgsApplication", SimpleNamespace(qgisSettingsDirPath=lambda: str(tmp_path)), raising=False)
    monkeypatch.setattr(core, "QgsVectorLayer", _Layer, raising=False)
    monkeypatch.setattr(core, "QgsRasterLayer", type("RasterLayer", (), {}), raising=False)
    project = SimpleNamespace(addMapLayer=added.append, transformContext=lambda: None)
    monkeypatch.setattr(core, "QgsProject", SimpleNamespace(instance=lambda: project), raising=False)
    monkeypatch.setattr(project_control, "_summary", lambda layer: {"source": layer.source()})

    @contextmanager
    def writer(path):
        with open(path, "wb") as output:
            yield output.write

    store = SimpleNamespace(new_path=lambda name, size: str(tmp_path / name), writer=writer)
    if hasattr(project_control, "data_store"):
        monkeypatch.setattr(project_control.data_store, "store_for", lambda: store)
    return added


def test_add_layer_resolves_each_name_once(resolver, qgis_layers, monkeypatch):
    """The probe, its redirects and the download used to resolve the name each, up to 3 s apiece (audit of 13/11)."""
    def fetch(url, **options):
        if options.get("headers_only"):
            if url.endswith("/moved.geojson"):
                return SimpleNamespace(status=302, headers={"location": "/a.geojson"})
            return SimpleNamespace(status=200, headers={"content-type": "application/geo+json"})
        options["sink"](b'{"type": "FeatureCollection", "features": []}')
        return SimpleNamespace(status=200, headers={"content-type": "application/geo+json"})
    monkeypatch.setattr(project_control, "fetch", fetch)
    summary = project_control.add_layer("https://data.example.org/moved.geojson")
    assert summary["source"].endswith("a.geojson") and len(qgis_layers) == 1
    assert qgis_layers[0].options.loadDefaultStyle is False  # a style carried by a file of the web is not run
    assert resolver.asked == ["data.example.org"]
    project_control.add_layer("https://data.example.org/moved.geojson")
    assert resolver.asked == ["data.example.org"] * 2  # the next call resolves it again: nothing is kept between calls


def test_direct_file_identity_distinguishes_exports_without_citing_private_paths(resolver, qgis_layers, monkeypatch):
    source_metadata = project_control.source_metadata
    requested = []

    def fetch(url, **options):
        requested.append(url)
        if not options.get("headers_only"):
            options["sink"](b'{"type": "FeatureCollection", "features": []}')
        return SimpleNamespace(status=200, headers={"content-type": "application/geo+json"})

    monkeypatch.setattr(project_control, "fetch", fetch)
    origin = "https://data.example.org/"
    for query in ("selection=east", "selection=west"):
        project_control.add_layer(origin + "private-path/export.geojson?" + query, name="Export")
    first, second = [source_metadata.sources_of(layer)[0] for layer in qgis_layers]
    assert first["id"] != second["id"]
    assert first["page"] == second["page"] == origin
    assert source_metadata.served_from(qgis_layers[0]) == origin  # its site is known to Auto (core/agent/sites.py)
    assert first["platform"] == first["page"].split("/")[2]
    assert first["file_access"] == "download" and first["service"] == "https_file"
    assert "private-path" not in repr(first) and "selection" not in repr(second)
    assert len(requested) == 4  # only the ordinary probe and download for each file


def test_add_layer_still_refuses_a_name_resolving_to_a_local_address(resolver, qgis_layers, monkeypatch):
    resolver.address = "169.254.169.254"
    monkeypatch.setattr(project_control, "fetch", MagicMock(side_effect=AssertionError("nothing is asked")))
    with pytest.raises(ValueError, match="only a public address can be read"):
        project_control.add_layer("https://data.example.org/a.geojson")
    assert qgis_layers == []


# --- a platform that stalls is asked twice (2026-11-14, data.gouv.fr) -------------------------------------------------

def _answers(monkeypatch, *answers):
    """``fetch`` giving ``answers`` one after the other (an exception is raised); the timeouts asked are returned."""
    left, timeouts = list(answers), []

    def fetch(url, **options):
        timeouts.append(options["timeout_ms"])
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(project_control, "fetch", fetch)
    return timeouts


_FOUND = SimpleNamespace(status=200, headers={}, content=b'{"data": [{"id": "a", "title": "Communes"}]}')


@pytest.mark.parametrize("first", [
    project_control.HttpFailure(project_control.TOO_LONG),
    SimpleNamespace(status=200, headers={}, content=b"<html>Service unavailable</html>"),
    SimpleNamespace(status=503, headers={}, content=b""),
], ids=["too long", "not JSON", "503"])
def test_a_search_that_stalled_is_asked_once_more(monkeypatch, first):
    timeouts = _answers(monkeypatch, first, _FOUND)
    remember = MagicMock()
    monkeypatch.setattr(project_control.source_metadata, "remember", remember)
    answer = project_control.search_open_data("communes")
    assert answer["count"] == 1
    remember.assert_called_once_with("datagouv", "https://www.data.gouv.fr", "datagouv", answer["datasets"])
    assert timeouts == list(project_control.SEARCH_TIMEOUTS_MS) and timeouts[0] < timeouts[1]


def test_a_search_that_stalled_twice_sends_the_model_elsewhere(monkeypatch):
    late = project_control.HttpFailure(project_control.TOO_LONG)
    timeouts = _answers(monkeypatch, late, late)
    with pytest.raises(ValueError, match="datagouv did not answer.*another platform"):
        project_control.search_open_data("communes")
    assert len(timeouts) == 2


@pytest.mark.parametrize("answer, message", [
    (project_control.HttpFailure(project_control.STOPPED), "did not answer: stopped"),  # the user pressed Stop
    (project_control.HttpFailure("Connection refused"), "Connection refused"),
    (SimpleNamespace(status=404, headers={}, content=b""), r"error \(404\)"),
], ids=["stopped", "refused", "404"])
def test_a_search_that_failed_for_good_is_asked_once(monkeypatch, answer, message):
    timeouts = _answers(monkeypatch, answer)
    with pytest.raises(ValueError, match=message) as failure:
        project_control.search_open_data("communes")
    assert len(timeouts) == 1 and "asked twice" not in str(failure.value)


@pytest.mark.parametrize("platform, failure", [
    ("datagouv", b'{"error": "catalogue unavailable"}'),
    ("opendatasoft", b'{"error_code": "UNAVAILABLE"}'),
    ("open_canada", b'{"success": false, "result": {"results": []}}'),
])
def test_a_catalogue_error_document_is_not_an_empty_search_page(monkeypatch, platform, failure):
    _answers(monkeypatch, SimpleNamespace(status=200, headers={}, content=failure))
    with pytest.raises(ValueError, match="did not return a catalogue result page"):
        project_control.search_open_data("Dijon 2025", platform=platform)


# --- a web basemap: one of the list, checked by one tile, added under the layers ------------------------------------

_PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class _Tiles:
    def __init__(self, source, name, provider):
        self.source, self.title, self.provider, self.rights = source, name, provider, None

    def isValid(self):
        return True

    def metadata(self):
        return SimpleNamespace(setRights=lambda rights: setattr(self, "rights", rights))

    def setMetadata(self, metadata):
        pass


@pytest.fixture
def basemap_project(monkeypatch):
    """What add_basemap needs of QGIS: a raster layer that opens, a project and its layer tree."""
    core = sys.modules["qgis.core"]
    registered, tree = [], []
    project = SimpleNamespace(addMapLayer=lambda layer, in_tree: registered.append((layer, in_tree)),
                              layerTreeRoot=lambda: SimpleNamespace(addLayer=tree.append))
    monkeypatch.setattr(core, "QgsRasterLayer", _Tiles, raising=False)
    monkeypatch.setattr(core, "QgsProject", SimpleNamespace(instance=lambda: project), raising=False)
    monkeypatch.setattr(project_control, "_summary", lambda layer, count_features=True: {"name": layer.title})
    monkeypatch.setattr(project_control, "_map_place", lambda: None)
    return SimpleNamespace(registered=registered, tree=tree)


def _tiles(monkeypatch, status=200, content=_PNG):
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return SimpleNamespace(status=status, headers={}, content=content)
    monkeypatch.setattr(project_control, "fetch", fetch)
    return asked


def test_a_basemap_of_the_list_goes_under_the_layers_with_its_attribution(basemap_project, monkeypatch):
    asked = _tiles(monkeypatch)
    assert project_control.add_basemap("esri_light_gray") == {"name": "Esri Light Gray (neutral)"}
    assert asked == ["https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/1/0/0"]
    (layer, in_tree), = basemap_project.registered
    assert in_tree is False and basemap_project.tree == [layer]  # appended to the tree: below every other layer
    assert layer.provider == "wms" and layer.source == (
        "type=xyz&url=https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}&zmax=23&zmin=0")
    assert layer.rights == ["Esri, HERE, Garmin, © OpenStreetMap contributors, and the GIS user community"]


@pytest.mark.parametrize("platform", ["carto_light", "carto_light_nolabels", "carto_dark", "carto_voyager"])
def test_carto_requires_a_key_before_any_notice_image_can_be_added(basemap_project, monkeypatch, platform):
    fetched = _tiles(monkeypatch)
    with pytest.raises(ValueError, match="API key"):
        project_control.add_basemap(platform)
    assert fetched == [] and basemap_project.registered == []


def test_a_carto_template_with_the_users_key_can_be_added(basemap_project, monkeypatch):
    _tiles(monkeypatch)
    address = "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png?key=example-user-key"
    project_control.add_basemap(address, extra_domains=f"{address}:xyz")
    assert len(basemap_project.registered) == 1
    assert "?key%3Dexample-user-key" in basemap_project.registered[0][0].source


def test_a_basemap_the_user_added_is_named_after_its_server(basemap_project, monkeypatch):
    _tiles(monkeypatch)
    address = "https://Tiles.example.org/{z}/{x}/{y}.png"
    summary = project_control.add_basemap(address.lower(), extra_domains=f"{address}:xyz")
    assert summary == {"name": "tiles.example.org"}
    assert basemap_project.registered[0][0].source == f"type=xyz&url={address}&zmax=19&zmin=0"
    assert project_control.add_basemap(address.lower(), name="Fond", extra_domains=f"{address}:xyz") == {"name": "Fond"}


@pytest.mark.parametrize("status, content, said", [
    (404, b"", "answered with an error \\(404\\)"), (200, b"<html>blocked</html>", "not with an image"),
])
def test_a_server_that_gives_no_tile_is_said_and_nothing_is_added(basemap_project, monkeypatch, status, content, said):
    _tiles(monkeypatch, status, content)
    with pytest.raises(ValueError, match=said):
        project_control.add_basemap("osm_tiles")
    assert basemap_project.registered == [] and basemap_project.tree == []


def test_only_a_basemap_is_added_as_a_basemap_and_an_address_is_never_taken(basemap_project, monkeypatch):
    monkeypatch.setattr(project_control, "fetch", MagicMock(side_effect=AssertionError("nothing is asked")))
    with pytest.raises(ValueError, match="is not a basemap"):
        project_control.add_basemap("ign_wfs")
    with pytest.raises(ValueError, match="not a basemap of the list"):
        project_control.add_basemap("https://evil.example.org/{z}/{x}/{y}.png")  # not in the user's list
    with pytest.raises(ValueError) as refused:
        project_control.search_open_data("communes", platform="nowhere")
    assert "datagouv" in str(refused.value) and "carto_light" not in str(refused.value)  # basemaps hold no data
    with pytest.raises(ValueError, match="holds"):  # a line of the configuration file that is no template
        project_control.add_basemap("tiles.example.org", extra_domains="tiles.example.org:xyz")
    with pytest.raises(ValueError, match="is a basemap"):
        project_control.search_open_data("communes", platform="osm_tiles")
    assert basemap_project.registered == []


def test_a_server_of_one_country_is_asked_where_the_map_is(basemap_project, monkeypatch):
    """2026-11-14: swisstopo, GSI and basemap.at have no tile for a quarter of the world; QGIS draws them well."""
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return SimpleNamespace(status=200 if url.endswith("/10/516/373.png") else 404, headers={}, content=_PNG)
    monkeypatch.setattr(project_control, "fetch", fetch)
    monkeypatch.setattr(project_control, "_map_place", lambda: (1.444, 43.604))
    address = "https://tiles.example.org/{z}/{x}/{y}.png"
    project_control.add_basemap(address, extra_domains=f"{address}:xyz")
    assert asked == ["https://tiles.example.org/10/516/373.png"] and len(basemap_project.registered) == 1
    monkeypatch.setattr(project_control, "_map_place", lambda: (140.0, 36.0))  # the map is elsewhere
    with pytest.raises(ValueError, match="move the map over the area it covers"):
        project_control.add_basemap(address, extra_domains=f"{address}:xyz")
    assert asked[-1] == "https://tiles.example.org/1/0/0.png"


def test_a_listed_regional_source_can_be_checked_from_outside_its_coverage(basemap_project, monkeypatch):
    replies = iter([SimpleNamespace(status=404, content=b""), SimpleNamespace(status=200, content=_PNG)])
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return next(replies)

    monkeypatch.setattr(project_control, "fetch", fetch)
    monkeypatch.setattr(project_control, "_map_place", lambda: (0.0, 0.0))
    project_control.add_basemap("swisstopo_map")
    assert len(asked) == 2 and asked[0].endswith("/10/512/512.jpeg")
    assert asked[1].endswith("/10/533/360.jpeg")
    assert project_control._map_place() == (0.0, 0.0)
    assert len(basemap_project.registered) == 1


@pytest.mark.parametrize("status", [204, 301, 302, 303, 307, 308])
def test_an_empty_answer_or_redirect_does_not_add_a_blank_basemap(basemap_project, monkeypatch, status):
    _tiles(monkeypatch, status, b"")
    with pytest.raises(ValueError, match="not with an image|redirects"):
        project_control.add_basemap("osm_tiles")
    assert basemap_project.registered == [] and basemap_project.tree == []


@pytest.mark.parametrize("status", [204, 302, 404])
def test_an_unavailable_local_tile_still_tries_the_world_tile(basemap_project, monkeypatch, status):
    replies = iter([SimpleNamespace(status=status, content=b""), SimpleNamespace(status=200, content=_PNG)])
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return next(replies)

    monkeypatch.setattr(project_control, "fetch", fetch)
    monkeypatch.setattr(project_control, "_map_place", lambda: (1.444, 43.604))
    project_control.add_basemap("osm_tiles")
    assert asked == ["https://tile.openstreetmap.org/10/516/373.png", "https://tile.openstreetmap.org/1/0/0.png"]
    assert len(basemap_project.registered) == 1


# --- a point cloud: a local LAS or LAZ file, opened by its own provider ---------------------------------------------

@pytest.fixture
def cloud_project(monkeypatch, tmp_path):
    core = sys.modules["qgis.core"]
    added, providers = [], {"copc", "pdal"}
    monkeypatch.setattr(core, "QgsPointCloudLayer", _Tiles, raising=False)
    monkeypatch.setattr(core, "QgsProviderRegistry", SimpleNamespace(instance=lambda: SimpleNamespace(
        providerMetadata=lambda name: object() if name in providers else None)), raising=False)
    monkeypatch.setattr(core, "QgsProject", SimpleNamespace(instance=lambda: SimpleNamespace(addMapLayer=added.append)),
                        raising=False)
    monkeypatch.setattr(project_control, "_summary", lambda layer: {"name": layer.title, "provider": layer.provider})
    for name in ("tile.laz", "tile.copc.laz", "communes.gpkg"):
        (tmp_path / name).write_bytes(b"x")
    return SimpleNamespace(added=added, providers=providers, folder=tmp_path)


def test_a_las_file_is_a_point_cloud_whatever_kind_is_asked(cloud_project):
    folder = cloud_project.folder
    assert project_control.add_layer(str(folder / "tile.laz")) == {"name": "tile.laz", "provider": "pdal"}
    assert project_control.add_layer(str(folder / "tile.copc.laz"), name="sol", kind="raster") == {
        "name": "sol", "provider": "copc"}
    assert len(cloud_project.added) == 2


def test_what_is_no_local_point_cloud_file_is_refused_as_one(cloud_project, monkeypatch):
    monkeypatch.setattr(project_control, "fetch", MagicMock(side_effect=AssertionError("nothing is asked")))
    with pytest.raises(ValueError, match="from a local file"):
        project_control.add_layer("https://data.example.org/tile.laz")
    with pytest.raises(ValueError, match="is a .las, .laz or .copc.laz file"):
        project_control.add_layer(str(cloud_project.folder / "communes.gpkg"), kind="point_cloud")
    cloud_project.providers.discard("pdal")
    with pytest.raises(ValueError, match="built without PDAL"):
        project_control.add_layer(str(cloud_project.folder / "tile.laz"))
    assert project_control.add_layer(str(cloud_project.folder / "tile.copc.laz"))["provider"] == "copc"
    assert len(cloud_project.added) == 1


# --- a place: asked to a geocoder of the list, never to a platform of another kind ----------------------------------

def test_a_place_is_asked_to_a_geocoder_of_the_list(monkeypatch):
    asked = []

    def fetch(url, **options):
        asked.append(url)
        return SimpleNamespace(status=200, headers={}, content=(
            b'{"features": [{"geometry": {"type": "Point", "coordinates": [1.44, 43.6]}, "properties": {"name": "Toulouse"}}]}'))
    monkeypatch.setattr(project_control, "fetch", fetch)
    found = project_control.find_place("Toulouse", platform="photon", limit=2)
    assert asked == ["https://photon.komoot.io/api?q=Toulouse&limit=2"]
    assert found["count"] == 1 and found["places"][0]["name"] == "Toulouse" and found["platform"] == "photon"
    with pytest.raises(ValueError, match="does not find places"):
        project_control.find_place("Toulouse", platform="datagouv")
    with pytest.raises(ValueError, match="finds places, not datasets"):
        project_control.search_open_data("communes", platform="ign_geocoder")
    assert len(asked) == 1


@pytest.mark.parametrize("scope, crs, filter_applied, encoding, count, status", [
    ([2, 45, 3, 46], "EPSG:4326", False, None, 0, "equal"),
    ([2, 45, 3, 46], "EPSG:4326", False, None, 5, "different"),
    ([2, 45, 3, 46], "EPSG:4326", False, "geojson", 5, "different_method"),
    ([2, 45, 3, 46], "EPSG:4326", None, None, 5, "unverified"),
    ([2, 45, 4, 46], "EPSG:4326", False, None, 5, "different_area"),
    ([2, 45, 3, 46], "EPSG:3857", False, None, 5, "different_area"),
    ([2, 45, 3, 46], "", False, None, 5, "unverified"),
    ([2, 45, 3, 46], "EPSG:4326", False, None, True, "unverified"),
])
def test_wfs_replacement_counts_require_matching_scope_and_method(scope, crs, filter_applied, encoding, count, status):
    preview = {"bbox": [2, 45, 3, 46], "checked_at": "2026-12-13T00:00:00+00:00",
               "status": "empty_reported", "server_count": 0,
               "count_scope": {"bbox": [2, 45, 3, 46], "crs": "EPSG:4326"}}
    fallback = {"reference": {"platform": "wfs1", "id": "test:historic", "service": "wfs", "wfs_preview": preview}}
    observation = {"server_count": count, "attribute_filter_applied": filter_applied, "encoding": encoding,
                   "count_scope": {"bbox": scope, "crs": crs}}
    comparison = project_control.source_metadata.catalogue_comparison(fallback, {"requested_bbox": scope}, observation)
    assert comparison["reference"]["wfs_preview"] == preview
    expected = {"status": status}
    if status in ("equal", "different"):
        expected.update(reference_count=0, acquired_count=count)
    assert comparison["wfs_counts"] == expected
