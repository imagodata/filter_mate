# -*- coding: utf-8 -*-
"""The agent's sources against the real services: needs the network, reads public data, sends nothing else.

    docker run --rm -v "$PWD:/src:ro" -e FM_REPO=/tmp/copy qgis/qgis:ltr bash -c \\
        'mkdir /tmp/copy; cp -r /src/. /tmp/copy; python3 /tmp/copy/tests/qgis_headless/check_agent_sources_live.py'
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import Qgis, QgsApplication, QgsProject  # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {str(detail)[:300]}" if not condition else ""), flush=True)


def main():
    from filter_mate.adapters.agent.mcp_connection import McpConnection
    from filter_mate.adapters.public_api import project_control, wfs_catalog
    from filter_mate.core.agent.sources import BUILT_IN

    by_id = {source.id: source for source in BUILT_IN}
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    for identifier in ("datagouv_mcp", "statsmcp", "ckan_mcp", "osm_mcp", "socrata_mcp", "publicdata_au"):
        try:
            tools = McpConnection(by_id[identifier]).list_tools()
            check(f"{identifier}: lists tools", len(tools) > 0, tools)
        except Exception as exc:
            check(f"{identifier}: lists tools", False, exc)
    connection = McpConnection(by_id["datagouv_mcp"])
    remote = {tool.remote_name for tool in connection.list_tools()}
    check("data.gouv: search_datasets exists", "search_datasets" in remote, remote)
    answer = connection.call_tool("search_datasets", {"query": "communes", "page_size": 1})
    check("data.gouv: answers a search", "dataset" in answer.lower(), answer)

    for platform in ("datagouv", "opendatasoft", "data_gov_uk", "open_canada"):
        found = project_control.search_open_data("communes" if platform in ("datagouv", "opendatasoft") else "road", platform=platform, limit=3)
        check(f"{platform}: search", found["count"] > 0, found)

    # What data.gouv.fr lists for a portal it harvests are exports made on request: no size, no parts, and an
    # address that ends with the name of a format. GDAL cannot read them where they are.
    found = project_control.search_open_data("communes", platform="datagouv", limit=10)
    exports = [resource for dataset in found["datasets"] for resource in dataset["resources"]
               if resource["url"].endswith("/exports/geojson")]
    check("data.gouv: the GeoJSON export of a harvested portal is listed as geojson",
          exports and all(resource["format"] == "geojson" for resource in exports), found)
    toulouse = "https://data.toulouse-metropole.fr/api/explore/v2.1/catalog/datasets/communes/exports/"
    for export, spatial in (("geojson", True), ("shp", True), ("csv?use_labels=true", False)):
        label = f"Opendatasoft: the {export.split('?')[0]} export is copied and opened"
        try:
            summary = project_control.add_layer(toulouse + export, name="communes_" + export[:3])
            layer = QgsProject.instance().mapLayer(summary["layer_id"])
            check(label, summary["feature_count"] > 30 and layer.isSpatial() is spatial, summary)
        except ValueError as exc:
            check(label, False, exc)
    try:
        project_control.add_layer("https://www.data.gouv.fr/datasets/communes-france-1/")
        check("data.gouv: the page of a dataset is refused with its reason", False)
    except ValueError as exc:
        check("data.gouv: the page of a dataset is refused with its reason", "web page" in str(exc) or "error (" in str(exc), exc)

    found = project_control.search_open_data("commune admin express", platform="ign_wfs", limit=5)
    check("IGN: finds communes", found["count"] > 0 and ":commune" in " ".join(d["id"].lower() for d in found["datasets"]), found)
    typename = next(d["id"] for d in found["datasets"] if d["id"].lower().endswith(":commune"))
    summary = project_control.add_service_layer("ign_wfs", typename, name="communes_ign")
    check("IGN: a WFS layer opens", summary["provider_type"] == "WFS" and summary["name"] == "communes_ign", summary)
    # A web service is read where the map shows it only: a few features, never the layer as a whole.
    import qgis.utils
    from types import SimpleNamespace
    from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle
    from qgis.gui import QgsMapCanvas
    from filter_mate.adapters.public_api import introspection
    try:
        introspection.sample_features("communes_ign")
        check("IGN: a WFS layer is not sampled without a map", False)
    except ValueError as exc:
        check("IGN: a WFS layer is not sampled without a map", "no map here" in str(exc), exc)
    canvas = QgsMapCanvas()
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    canvas.setExtent(QgsRectangle(150000, 5395000, 170000, 5410000))  # around Toulouse
    before = qgis.utils.iface
    qgis.utils.iface = SimpleNamespace(mapCanvas=lambda: canvas)
    try:
        sample = introspection.sample_features("communes_ign", limit=3, geometry=True)
        check("IGN: a few features of what the map shows", 1 <= len(sample["features"]) <= 3
              and sample["scope"] == "the features the map shows" and sample["features"][0]["attributes"], sample)
        for options, label in (({"expression": '"population" > 1'}, "an expression"), ({"selected_only": True}, "the selection")):
            try:
                introspection.sample_features("communes_ign", **options)
                check(f"IGN: a WFS sample refuses {label}", False)
            except ValueError as exc:
                check(f"IGN: a WFS sample refuses {label}", "web service" in str(exc), exc)
        try:
            introspection.layer_statistics("communes_ign")
            check("IGN: statistics of a WFS layer stay refused", False)
        except ValueError as exc:
            check("IGN: statistics of a WFS layer stay refused", "web service" in str(exc), exc)
    finally:
        qgis.utils.iface = before
    communes = QgsProject.instance().mapLayersByName("communes_ign")[0]
    check("IGN: the communes are drawn at every scale", not communes.hasScaleBasedVisibility() and "note" not in summary,
          summary)
    # 2026-11-23: each move of the map downloads what the view holds; zoomed out over Toulouse, 406,007 buildings.
    summary = project_control.add_service_layer("ign_wfs", "BDTOPO_V3:batiment", name="batiments_ign")
    buildings = QgsProject.instance().mapLayersByName("batiments_ign")[0]
    check("IGN: the BD TOPO buildings are drawn only closer than 1:25,000", buildings.hasScaleBasedVisibility()
          and round(buildings.minimumScale()) == 25000 and "1:25,000" in summary.get("note", ""), summary)
    check("IGN: and drawn at 1:25,000 itself", buildings.isInScaleRange(25000.000000006)
          and not buildings.isInScaleRange(25100), buildings.minimumScale())
    from filter_mate.filtermate_api.accessors import AddedServiceLayer
    check("IGN: the answer, note and all, is what the chat and the REST API return",
          AddedServiceLayer(**summary).note == summary["note"], summary)
    summary = project_control.add_service_layer("ign_wfs", "BDTOPO_V3:troncon_de_route", name="routes_ign")
    roads = QgsProject.instance().mapLayersByName("routes_ign")[0]
    check("IGN: the BD TOPO roads are drawn only closer than 1:100,000", roads.hasScaleBasedVisibility()
          and round(roads.minimumScale()) == 100000 and "1:100,000" in summary.get("note", ""), summary)
    try:
        project_control.add_service_layer("ign_wfs", "invented:layer' url='https://evil.example.org/wfs")
        check("IGN: a layer it does not list is refused", False)
    except ValueError:
        check("IGN: a layer it does not list is refused", True)

    for platform, query, west, east in (("ign_geocoder", "Toulouse", 1.2, 1.7), ("photon", "Toulouse", 1.2, 1.7),
                                        ("ign_geocoder", "8 place du Capitole Toulouse", 1.43, 1.46)):
        try:
            found = project_control.find_place(query, platform=platform, limit=3)
            first = found["places"][0] if found["places"] else {}
            check(f"{platform}: finds {query}", found["count"] > 0 and west < first["longitude"] < east
                  and 43.4 < first["latitude"] < 43.8 and first["extent_wkt"].startswith("POLYGON(("), found)
        except ValueError as exc:
            check(f"{platform}: finds {query}", False, exc)

    for platform, query in (("ibge_br", "municipio"), ("prg_pl", "gmina"), ("bkg_de", "Gemeinden"),
                            ("pdok_admin_nl", "gemeenten"), ("pdok_cbs_nl", "buurten"),
                            ("ign_es", "unidad administrativa"), ("scb_se", "tatorter 2025"),
                            ("grb_be", "gebouw aan de grond"), ("ign_ar", "departamento"), ("census_us", "counties")):
        listed = project_control.search_open_data(query, platform=platform, limit=3)
        check(f"{platform}: its capabilities are accepted and searched", bool(listed.get("datasets")), listed)

    scenes = project_control.search_imagery(bbox=[1.3, 43.5, 1.5, 43.7], start="2026-06-01", end="2026-10-31", max_cloud=20, limit=2)
    check("Earth Search: scenes", scenes["count"] > 0 and scenes["datasets"][0]["resources"], scenes)
    visual = next(r for r in scenes["datasets"][0]["resources"] if r["format"] == "visual")
    image = project_control.add_layer(visual["url"], name="sentinel", kind="raster")
    layer = QgsProject.instance().mapLayersByName("sentinel")
    check("Earth Search: the image opens without downloading it", image["layer_kind"] == "raster" and layer and layer[0].bandCount() >= 3, image)


if __name__ == "__main__":
    app = QgsApplication([], True)
    app.initQgis()
    root = tempfile.mkdtemp()
    os.symlink(os.environ.get("FM_REPO", "/src"), os.path.join(root, "filter_mate"))
    sys.path.insert(0, root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    print(f"{RESULTS.count(True)}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if RESULTS.count(False) else 0)
