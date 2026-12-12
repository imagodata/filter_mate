"""Published metadata and dated QGIS observations for products used in the bundled collections."""
from __future__ import annotations

from .bathymetry import EMODNET_DTM, GEBCO_GRID, LITTO3D_FINISTERE, LITTO3D_SPEC

BD_TOPO = "https://www.data.gouv.fr/datasets/bd-topo-r"
DDT_PERRIGNY = "https://www.data.gouv.fr/datasets/zonage-reglementaire-du-pprn-inondation-de-la-commune-de-perrigny-les-dijon-en-cote-dor-1"
GEORISQUES = "https://www.georisques.gouv.fr/acceder-la-carte-interactive-aux-bases-de-donnees-et-lapi"
EARTH_SEARCH = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a"
SENTINEL_BANDS = "https://sentiwiki.copernicus.eu/web/s2-products"
SENTINEL_LICENCE = "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice"
GMRT = "https://www.gmrt.org/services/gridserverinfo.php"
GMRT_LICENCE = "https://www.gmrt.org/about/terms_of_use.php"

_BD_TOPO = {"publisher": "IGN", "kind": "Vector features", "access": "WFS", "format": "GML",
            "resolution": "Metre-level positional accuracy",
            "licence": "Licence Ouverte / Open Licence 2.0",
            "coverage": "Check the bounds of the requested WFS layer and the edition for your area."}
_GMRT = {"publisher": "GMRT · Lamont-Doherty Earth Observatory", "kind": "Numerical elevation grid",
         "access": "GridServer sends a GeoTIFF for the requested longitude and latitude bounds.", "format": "GeoTIFF",
         "resolution": "Grid spacing depends on the request. Read the loaded raster for its native pixel size."}

DECLARATIONS = {
    ("ign_wfs", "BDTOPO_V3:batiment"): ((BD_TOPO, _BD_TOPO),),
    ("ign_wfs", "BDTOPO_V3:troncon_de_route"): ((BD_TOPO, _BD_TOPO),),
    ("georisques_wfs", "ms:PPRN_PERIMETRE_INOND"): ((GEORISQUES, {
        "publisher": "Géorisques", "kind": "Vector features", "access": "WFS", "format": "GML",
        "coverage": "The WFS declares global bounds. Check coverage locally and obtain the regulatory zoning from the local plan."}),),
    ("datagouv", "67377699831ee9d824c40cbc"): ((DDT_PERRIGNY, {
        "publisher": "DDT Côte-d’Or", "kind": "Vector features",
        "coverage": "Perrigny-lès-Dijon, Côte-d’Or. Check the published bounds for the requested area.",
        "date": "Plan approved on 2009-12-31", "licence": "Licence Ouverte / Open Licence 2.0",
        "format": "ESRI Shapefile", "access": "Download the archive from the public dataset page."}),),
    ("earth_search", "sentinel-2-l2a"): (
        (EARTH_SEARCH, {"publisher": "Copernicus Sentinel-2 · Element 84 Earth Search",
                        "kind": "Satellite reflectance rasters", "format": "Cloud Optimized GeoTIFF",
                        "access": "STAC search by area and acquisition date, then open the chosen band.",
                        "date": "Acquisition date depends on the scene.",
                        "coverage": "Use the published scene footprint. Check cloud cover and usable pixels separately."}),
        (SENTINEL_BANDS, {"resolution": "10 m for the red and near-infrared bands used for NDVI."}),
        (SENTINEL_LICENCE, {"licence": "Copernicus Sentinel data terms"})),
    ("emodnet_bathymetry", "emodnet__mean"): (
        (EMODNET_DTM, {"publisher": "EMODnet Bathymetry Consortium", "kind": "Numerical elevation grid",
                       "coverage": "European seas and the Caribbean tile.",
                       "date": "2024 edition", "resolution": "1/16 arc-minute",
                       "vertical": "Lowest Astronomical Tide (LAT) for the standard DTM."}),
        ("https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=GetCapabilities",
         {"access": "WCS GetCoverage of emodnet__mean on the chosen extent.", "format": "GeoTIFF"})),
    ("shom_bathymetry", "litto3d-finistere-2014"): (
        (LITTO3D_FINISTERE, {"publisher": "Shom · IGN", "kind": "Numerical elevation grid",
                            "coverage": "Surveyed coastal areas of Finistère.",
                            "date": "2014 edition", "format": "ESRI ASCII Grid"}),
        ("https://www.data.gouv.fr/datasets/litto3d-finistere-2014", {"licence": "Licence Ouverte / Open Licence 2.0"}),
        ("https://services.data.shom.fr/INSPIRE/telechargement/prepackageGroup/LITTO3D_FINISTR_2014_PACK_DL",
         {"access": "Choose a tile in the Shom archive catalogue."}),
        (LITTO3D_SPEC, {"vertical": "IGN69 for mainland France. Verify the selected tile metadata."})),
    ("gebco_bathymetry", "GEBCO_2026"): ((GEBCO_GRID, {
        "publisher": "GEBCO", "kind": "Numerical elevation grid", "coverage": "Global ocean and land.",
        "date": "2026 edition", "resolution": "15 arc-seconds", "format": "NetCDF",
        "vertical": "Mean Sea Level assumed. Some shallow-water inputs use a different reference.",
        "access": "Choose a subset or the corresponding source-type grid on the GEBCO download page.",
        "licence": "Public domain with attribution under the GEBCO terms."}),),
    ("gmrt_bathymetry", "topo"): (
        (GMRT, {**_GMRT, "coverage": "Global synthesis with a background grid where higher-resolution data are absent."}),
        (GMRT_LICENCE, {"licence": "Creative Commons Attribution 4.0"})),
    ("gmrt_bathymetry", "topo-mask"): (
        (GMRT, {**_GMRT, "coverage": "Ocean survey contribution. Gaps remain NoData."}),
        (GMRT_LICENCE, {"licence": "Creative Commons Attribution 4.0"})),
}

# These are observations on a stated extent or asset, independent of the catalogue's declared coverage.
_PERRIGNY = (4.9985, 47.238, 5.033, 47.269)
_ATLANTIC = (-30.03, -30.03, -30.0, -30.0)
QGIS_CHECKS = {
    ("ign_wfs", "BDTOPO_V3:batiment"): ("2026-12-12", "QGIS 3.44 · 931 buildings read near Perrigny-lès-Dijon.", _PERRIGNY),
    ("ign_wfs", "BDTOPO_V3:troncon_de_route"): ("2026-12-12", "QGIS 3.44 · 409 road segments read near Perrigny-lès-Dijon.", _PERRIGNY),
    ("georisques_wfs", "ms:PPRN_PERIMETRE_INOND"): ("2026-12-12", "QGIS 3.44 · 7 plan perimeters read near Perrigny-lès-Dijon.",
                                                 (4.98, 47.225, 5.045, 47.285)),
    ("datagouv", "67377699831ee9d824c40cbc"): ("2026-12-12", "QGIS 3.44 · 2 zoning features read from the DDT WFS.", _PERRIGNY),
    ("earth_search", "sentinel-2-l2a"): ("2026-12-12", "QGIS 3.44 · both bands opened and NDVI checked on S2A_31TCJ_20210614_0_L2A.",
                                       (1.42, 43.59, 1.44, 43.61)),
    ("emodnet_bathymetry", "emodnet__mean"): (
        "2026-12-12", "QGIS 4.4 · opened a numerical 10 × 9 GeoTIFF near Brest. Values ranged from 5.06 to 78.60.",
        (-4.55, 48.33, -4.54, 48.34)),
    ("gebco_bathymetry", "GEBCO_2026"): (
        "2026-12-12", "QGIS 4.4 · opened a 3 × 3 NetCDF subset near Brest. The subset had no CRS assigned in QGIS.",
        (-4.55, 48.33, -4.54, 48.34)),
    ("shom_bathymetry", "litto3d-finistere-2014"): (
        "2026-12-12", "QGIS 4.4 · read the test point on tile 0141_6831 at 1 m resolution after assigning the published Lambert-93 CRS.",
        (-4.55, 48.33, -4.54, 48.34)),
    ("gmrt_bathymetry", "topo"): ("2026-12-12", "QGIS 3.44 · 3,465 of 3,520 valid pixels on a 0.03° Atlantic extent.", _ATLANTIC),
    ("gmrt_bathymetry", "topo-mask"): ("2026-12-12",
                                     "QGIS 3.44 · the raster opened, with 0 of 3,520 valid pixels on the same Atlantic extent.", _ATLANTIC),
}
