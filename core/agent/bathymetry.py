"""Published bathymetry catalogues and a bounded request description for GMRT grids."""
from __future__ import annotations

import math
from urllib.parse import urlencode

EMODNET_DTM = "https://emodnet.ec.europa.eu/en/bathymetry"
GEBCO_GRID = "https://www.gebco.net/data-products-gridded-bathymetry-data/gebco2026-grid"
LITTO3D_FINISTERE = "https://diffusion.shom.fr/donnees/altimetrie-littorale/bretagne/litto3dr-finistere-2014.html"
LITTO3D_SPEC = "https://services.data.shom.fr/static/specifications/DC%20LITTO3D%202025.pdf"

BATHYMETRY_WMS = (
    ("emodnet_bathymetry", "EMODnet Bathymetry (WMS)", "https://ows.emodnet-bathymetry.eu/wms",
     "European seas and adjacent waters. Rendered seabed relief."),
    ("gebco_bathymetry", "GEBCO Bathymetry (WMS)", "https://wms.gebco.net/mapserv",
     "Worldwide. Images of the GEBCO ocean and land elevation grid."),
    ("shom_bathymetry", "Shom coastal maps (WMS)", "https://services.data.shom.fr/INSPIRE/wms/r",
     "French marine and coastal coverage. Rendered reference layers including coastal bathymetry."),
)
GMRT_PRODUCTS = ("topo", "topo-mask")

_CATALOGUES = (
    {"name": "Shom Litto3D", "regions": ("france",), "kind": "numeric_grid",
     "url": "https://shom.fr/fr/nos-domaines-dexpertise/altimetrie-littorale", "wms_source": "shom_bathymetry",
     "coverage": "French coastal products for available survey areas. Consult the tile catalogue for exact coverage.",
     "vertical": "Litto3D uses the legal height reference of each area. The specification lists IGN69 for mainland France.",
     "vertical_reference": LITTO3D_SPEC},
    {"name": "EMODnet Bathymetry", "regions": ("europe", "france"), "kind": "numeric_grid",
     "url": EMODNET_DTM, "wms_source": "emodnet_bathymetry",
     "coverage": "European seas and selected regional high-resolution products.",
     "vertical": "The standard 2024 DTM is published at Lowest Astronomical Tide (LAT). Check the edition and whether it is the separate Mean Sea Level product.",
     "vertical_reference": EMODNET_DTM},
    {"name": "NOAA NCEI bathymetry", "regions": ("usa",), "kind": "survey_catalogue",
     "url": "https://www.ncei.noaa.gov/maps/bathymetry/",
     "coverage": "Survey and elevation model catalogue, including CUDEM and multibeam data.",
     "vertical": "Check the survey or coastal model's vertical reference."},
    {"name": "GEBCO gridded bathymetry", "regions": ("world",), "kind": "numeric_grid",
     "url": GEBCO_GRID, "wms_source": "gebco_bathymetry",
     "coverage": "Worldwide. The global grid and source-type grid are available as downloads.",
     "vertical": "GEBCO_2026 assumes Mean Sea Level. Some shallow-water inputs use a different reference. Elevations are signed in metres.",
     "vertical_reference": GEBCO_GRID},
    {"name": "GMRT Global Multi-Resolution Topography", "regions": ("world",), "kind": "numeric_grid",
     "url": "https://www.gmrt.org/services/gridserverinfo.php",
     "coverage": "Worldwide relief with higher-resolution data where available.",
     "vertical": "GridServer returns elevation in metres. The vertical reference for the requested grid remains unverified."},
)


def sources(region="world", bbox=None, high_resolution_only=False):
    rows = [dict(row) for row in _CATALOGUES
            if region == "world" or region in row["regions"] or "world" in row["regions"]]
    if region == "world":
        rows.sort(key=lambda row: "world" not in row["regions"])
    answer = {"sources": rows, "coverage_checked": False}
    if bbox is None:
        return answer
    if len(bbox) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in bbox):
        raise ValueError("Provide [west, south, east, north] in EPSG:4326.")
    west, south, east, north = bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("Bounds must be ordered in EPSG:4326. Split areas that cross the antimeridian.")
    product = "topo-mask" if high_resolution_only else "topo"
    query = urlencode({"west": west, "south": south, "east": east, "north": north,
                       "layer": product, "format": "geotiff"})
    answer["grid_request"] = {"source": "gmrt_bathymetry", "format": "geotiff", "bbox": list(bbox),
                              "url": "https://www.gmrt.org/services/GridServer?" + query,
                              "coordinates_sent_on_download": True, "product": product,
                              "gap_policy": "NoData outside the GMRT high-resolution contribution" if high_resolution_only
                              else "Includes a background elevation grid where high-resolution data are absent"}
    return answer
