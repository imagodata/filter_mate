"""Local Agent collections and portable, explicitly bound Processing inputs."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from .open_data import source_problem
from .bathymetry import EMODNET_DTM, GEBCO_GRID, LITTO3D_FINISTERE, LITTO3D_SPEC
from .library_products import (ADMIN_EXPRESS, ADMIN_EXPRESS_2026, ADMIN_EXPRESS_CARTO, ADMIN_EXPRESS_EDITIONS,
                               EUROSTAT_EXAMPLE, EUROSTAT_POPULATION, GISCO_GEOJSON, GISCO_TERMS, NUTS_REGIONS)
from .skills import hidden_character

MAX_BYTES = 16_384
MAX_ENTRIES = 24
_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_ALGORITHM = re.compile(r"[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.:-]+\Z")
_PARAMETER = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,63}\Z")
_REVISION = re.compile(r"[a-f0-9]{64}\Z")


def _text(value, label, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or hidden_character(value):
        raise ValueError(f"Invalid collection {label}")
    return value.strip()


def _identifiers(values, label):
    if not isinstance(values, list) or len(values) > 12 or not all(isinstance(item, str) and _ID.fullmatch(item) for item in values):
        raise ValueError(f"Invalid collection {label}")
    return list(dict.fromkeys(values))


def _roles(roles):
    if not isinstance(roles, list) or not 1 <= len(roles) <= 8:
        raise ValueError("A collection recipe needs one to eight input roles")
    bindings = {}
    for role in roles:
        if (not isinstance(role, dict) or set(role) - {"parameter", "label", "geometry", "fields"}
                or not {"parameter", "label", "geometry"} <= role.keys()):
            raise ValueError("An input role needs its Processing parameter, label and geometry")
        parameter = _text(role["parameter"], "parameter name", 64)
        geometry = _text(role["geometry"], "geometry", 16)
        if not _PARAMETER.fullmatch(parameter) or parameter in bindings or geometry not in ("point", "line", "polygon", "raster"):
            raise ValueError("Invalid or repeated collection input role")
        bindings[parameter] = {"parameter": parameter, "label": _text(role["label"], "role label", 80), "geometry": geometry}
        fields = role.get("fields", [])
        if not isinstance(fields, list) or len(fields) > 12 or (geometry == "raster" and fields):
            raise ValueError("A vector input role can require up to twelve fields")
        if fields:
            bindings[parameter]["fields"] = list(dict.fromkeys(_text(name, "field name", 120) for name in fields))
    return list(bindings.values())


def _recipe(value):
    if not isinstance(value, dict) or set(value) - {"algorithm", "roles", "layout"} or not {"algorithm", "roles"} <= value.keys():
        raise ValueError("A collection recipe needs an algorithm and input roles")
    algorithm = _text(value["algorithm"], "algorithm", 180)
    if not _ALGORITHM.fullmatch(algorithm):
        raise ValueError("Invalid collection algorithm")
    cleaned = {"algorithm": algorithm, "roles": _roles(value["roles"])}
    if "layout" in value:
        cleaned["layout"] = _text(value["layout"], "layout title", 100)
    return cleaned


def reference(value, *, include_review=False):
    fields = {"title", "url", "kind", "author", "year", "version"}
    if include_review:
        fields.add("review")
    if not isinstance(value, dict) or set(value) - fields:
        raise ValueError("Invalid reference metadata")
    url = _text(value.get("url"), "reference link", 350)
    if not url.startswith("https://") or source_problem(url, True):
        raise ValueError("A reference needs a public HTTPS link")
    kind = value.get("kind", "documentation")
    if kind not in ("publication", "software", "documentation"):
        raise ValueError("Unknown reference type")
    row = {"title": _text(value.get("title"), "reference title", 120), "url": url, "kind": kind}
    for key in ("author", "year", "version"):
        if value.get(key):
            row[key] = _text(value[key], key, 120)
    if "review" in value:
        review = value["review"]
        if not isinstance(review, dict) or set(review) != {"method", "date"} or review["method"] != "manual":
            raise ValueError("Invalid method for reviewing a project reference")
        day = _text(review["date"], "review date", 10)
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError("Invalid date for reviewing a project reference")
        row["review"] = {"method": "manual", "date": day}
    return row


def collection(value):
    fields = {"version", "revision", "id", "title", "description", "prompt", "skills", "sources", "products", "references", "recipe"}
    if (not isinstance(value, dict) or set(value) - fields or type(value.get("version")) is not int
            or value["version"] != 1):
        raise ValueError("This collection format is unavailable")
    identifier = _text(value.get("id"), "identifier", 64)
    if not _ID.fullmatch(identifier):
        raise ValueError("Invalid collection identifier")
    cleaned = {"version": 1, "id": identifier, "title": _text(value.get("title"), "title", 100),
               "description": _text(value.get("description"), "description", 800),
               "prompt": _text(value.get("prompt"), "request", 2500),
               "skills": _identifiers(value.get("skills", []), "skills"),
               "sources": _identifiers(value.get("sources", []), "sources")}
    references = value.get("references", [])
    if not isinstance(references, list) or len(references) > 12:
        raise ValueError("Invalid collection references")
    cleaned["references"] = [reference(item) for item in references]
    products = value.get("products", [])
    if not isinstance(products, list) or len(products) > 12:
        raise ValueError("Invalid collection products")
    cleaned["products"] = []
    for row in products:
        if not isinstance(row, dict) or set(row) != {"source", "id", "title", "use"} or row["source"] not in cleaned["sources"]:
            raise ValueError("A product needs a declared source, identifier, title and use")
        cleaned["products"].append({**row, "id": _text(row["id"], "product identifier", 200),
                                    "title": _text(row["title"], "product title", 120),
                                    "use": _text(row["use"], "product use", 350)})
    if "recipe" in value:
        cleaned["recipe"] = _recipe(value["recipe"])
    if "revision" in value and value["revision"] != revision(cleaned):
        raise ValueError("The collection content does not match its declared revision")
    return cleaned


def revision(cleaned):
    """Revision of validated content, independent of JSON formatting or key order."""
    payload = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def recipe_origin(value):
    """Provenance and role requirements of a manually bound collection recipe."""
    if not isinstance(value, dict) or set(value) != {"id", "revision", "roles"}:
        raise ValueError("A collection recipe needs its original identifier, revision and roles")
    identifier = _text(value["id"], "identifier", 64)
    digest = _text(value["revision"], "revision", 64)
    if not _ID.fullmatch(identifier) or not _REVISION.fullmatch(digest):
        raise ValueError("Invalid collection recipe identifier or revision")
    return {"id": identifier, "revision": digest, "roles": _roles(value["roles"])}


def read_collection(data):
    if len(data) > MAX_BYTES:
        raise ValueError("This collection file is too large")
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError("The collection file is not valid JSON") from None
    return collection(value)


def write_collection(value):
    cleaned = collection(value)
    document = dict(cleaned, revision=revision(cleaned))
    data = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_BYTES:
        data = (json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("This collection file is too large")
    return data


BUILT_IN = (
    {"version": 1, "id": "walking-accessibility", "title": "Walking accessibility",
     "description": "Prepare a ten-minute service area from a map point on a walkable network.",
     "prompt": "/network-analysis Prepare a ten-minute walking service area from the point I supply. Check the network, "
               "snap tolerance and output geometry. Show me the parameters to review.",
     "skills": ["network-analysis", "processing-diagnostics"], "sources": ["ign_wfs"],
     "products": [{"source": "ign_wfs", "id": "BDTOPO_V3:troncon_de_route", "title": "BD TOPO road segments",
                   "use": "Candidate network input in France. Check access on foot and connectivity before routing."}],
     "references": [{"title": "QGIS network analysis", "url": "https://docs.qgis.org/3.44/en/docs/user_manual/processing_algs/qgis/networkanalysis.html"}]},
    {"version": 1, "id": "territorial-study", "title": "Buildings and zoning study",
     "description": "Find buildings and zoning, intersect the layers and prepare a map with sources and units.",
     "prompt": "Help me prepare a buildings and zoning study for my work area. Check the coverage, dates and declared "
               "licences before choosing the inputs. Verify the intersection and help me prepare the map and report.",
     "skills": ["datasets", "analysis", "deliver"], "sources": ["ign_wfs", "georisques_wfs", "datagouv"],
     "products": [{"source": "ign_wfs", "id": "BDTOPO_V3:batiment", "title": "BD TOPO buildings",
                   "use": "Building footprints for overlay. Check the edition and geographic coverage."},
                  {"source": "georisques_wfs", "id": "ms:PPRN_PERIMETRE_INOND", "title": "Flood prevention plan perimeters",
                   "use": "Locate plan perimeters. For zoning, check a zoning layer for the named territory and date."},
                  {"source": "datagouv", "id": "67377699831ee9d824c40cbc", "title": "Flood zoning in Perrigny-lès-Dijon",
                   "use": "Local example from DDT Côte-d’Or. Applies to Perrigny-lès-Dijon and the plan approved on 31 December 2009."}],
     "recipe": {"algorithm": "native:intersection", "layout": "Buildings and zoning study", "roles": [
         {"parameter": "INPUT", "label": "Buildings", "geometry": "polygon"},
         {"parameter": "OVERLAY", "label": "Zoning", "geometry": "polygon"}]},
     "references": [{"title": "BD TOPO", "url": "https://cartes.gouv.fr/rechercher-une-donnee/dataset/IGNF_BD-TOPO"},
                    {"title": "Géorisques datasets and services",
                     "url": "https://www.georisques.gouv.fr/acceder-la-carte-interactive-aux-bases-de-donnees-et-lapi"},
                    {"title": "PPRN Perrigny-lès-Dijon", "author": "DDT Côte-d’Or",
                     "url": "https://www.data.gouv.fr/datasets/zonage-reglementaire-du-pprn-inondation-de-la-commune-de-perrigny-les-dijon-en-cote-dor-1"}]},
    {"version": 1, "id": "france-municipal-boundaries", "title": "Municipal boundaries in France",
     "description": "Choose municipal boundaries for a map or an analysis tied to the 2026 official geographic code.",
     "prompt": "/datasets Compare the latest cartographic commune boundaries and the 2026 Admin Express COG "
               "edition over my work area on the IGN WFS. Check the published identifiers, edition, licence "
               "and coverage before proposing an acquisition.",
     "skills": ["datasets", "open-data"], "sources": ["ign_wfs"],
     "products": [{"source": "ign_wfs", "id": ADMIN_EXPRESS_CARTO, "title": "Admin Express COG CARTO communes",
                   "use": "Use generalized boundaries for a thematic map when a fixed edition is unnecessary."},
                  {"source": "ign_wfs", "id": ADMIN_EXPRESS_2026, "title": "Admin Express COG 2026 communes",
                   "use": "Use the fixed 2026 geometry with tables keyed to the same official geographic code."}],
     "references": [{"title": "Admin Express dataset and licence", "url": ADMIN_EXPRESS},
                    {"title": "Admin Express COG 2026 edition", "url": ADMIN_EXPRESS_EDITIONS}]},
    {"version": 1, "id": "europe-regional-population", "title": "Regional population in Europe",
     "description": "Compare population across European regions using GISCO 2024 boundaries and Eurostat counts for 2024.",
     "prompt": "/analysis Help me compare population in Arlon and Luxembourg using the NUTS 2024 polygons and the Eurostat "
               "2024 CSV from the library. First check whether both files are in the project. Verify one table row per "
               "code before proposing a join from NUTS_ID to geo with OBS_VALUE. Report unmatched codes and cite both sources.",
     "skills": ["analysis", "datasets", "deliver"], "sources": ["gisco", "eurostat"],
     "products": [{"source": "gisco", "id": NUTS_REGIONS, "title": "GISCO NUTS 3 boundaries 2024",
                   "use": "Use the statistical regions at 1:10,000,000 for regional comparison. Review the GISCO use terms."},
                  {"source": "eurostat", "id": "demo_r_pjanaggr3", "title": "Eurostat population by NUTS 3",
                   "use": "The example CSV selects total residents on 1 January 2024 for BE341 and LU000. Join on geo."}],
     "references": [{"title": "NUTS 3 GeoJSON 2024", "url": GISCO_GEOJSON},
                    {"title": "GISCO boundary use terms", "url": GISCO_TERMS},
                    {"title": "Eurostat 2024 CSV for Arlon and Luxembourg", "url": EUROSTAT_EXAMPLE},
                    {"title": "Eurostat population by NUTS 3", "url": EUROSTAT_POPULATION}]},
    {"version": 1, "id": "coastal-bathymetry", "title": "Coastal bathymetry",
     "description": "Compare rendered charts, numerical grids and surveys for a coastal area.",
     "prompt": "/bathymetry Compare the bathymetry products for my work area. Check reference datum, resolution, sign "
               "and units. Include the documentation for the best numerical grid.",
     "skills": ["bathymetry", "datasets"],
     "sources": ["shom_bathymetry", "emodnet_bathymetry", "gebco_bathymetry", "gmrt_bathymetry"],
     "products": [{"source": "emodnet_bathymetry", "id": "emodnet__mean", "title": "EMODnet DTM 2024",
                   "use": "Check the LAT numerical grid and its resolution over the requested area."},
                  {"source": "shom_bathymetry", "id": "litto3d-finistere-2014", "title": "Litto3D Finistère 2014",
                   "use": "Check the tile extent and its vertical reference before using the coastal elevation model."},
                  {"source": "gebco_bathymetry", "id": "GEBCO_2026", "title": "GEBCO_2026 Grid",
                   "use": "Use the numerical grid and its source-type companion to assess the local data."},
                  {"source": "gmrt_bathymetry", "id": "topo", "title": "GMRT elevation grid",
                   "use": "Compare the loaded grid with the required resolution and the sources of the background grid."},
                  {"source": "gmrt_bathymetry", "id": "topo-mask", "title": "GMRT ocean survey contribution",
                   "use": "Request the masked grid when the analysis requires the GMRT high-resolution contribution."}],
     "references": [{"title": "EMODnet Bathymetry", "url": EMODNET_DTM},
                    {"title": "Litto3D Finistère 2014", "url": LITTO3D_FINISTERE},
                    {"title": "Litto3D product specification", "url": LITTO3D_SPEC},
                    {"title": "GEBCO_2026 Grid", "url": GEBCO_GRID}]},
    {"version": 1, "id": "sentinel-ndvi", "title": "Sentinel-2 and NDVI",
     "description": "Find a satellite scene and prepare NDVI from the red and near-infrared reflectance bands.",
     "prompt": "/imagery-analysis Find a suitable Sentinel-2 scene for my work area and date range. Check the red and "
               "near-infrared bands, grid and reflectance scale, then prepare a reviewed NDVI calculation.",
     "skills": ["imagery-analysis", "datasets"], "sources": ["earth_search", "copernicus_dataspace"],
     "recipe": {"algorithm": "filtermate:ndvi", "roles": [
         {"parameter": "RED", "label": "Red reflectance", "geometry": "raster"},
         {"parameter": "NIR", "label": "Near-infrared reflectance", "geometry": "raster"}]},
     "products": [{"source": "earth_search", "id": "sentinel-2-l2a", "title": "Sentinel-2 L2A scenes",
                   "use": "Choose a scene with both readable reflectance assets over the work area."}],
     "references": [{"title": "Earth Search STAC", "url": "https://github.com/Element84/earth-search"},
                    {"title": "Copernicus Data Space STAC",
                     "url": "https://documentation.dataspace.copernicus.eu/APIs/STAC.html"}]},
)
