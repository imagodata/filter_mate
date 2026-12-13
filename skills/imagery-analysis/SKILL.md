---
name: imagery-analysis
title: Prepare satellite imagery and NDVI
description: Satellite scenes, bands and NDVI
metadata:
  version: 7
  plugin_min: 5.1.5
  audience: chat
  tools: search_imagery, add_layer, describe_layer, describe_algorithm, processing_catalogue, propose_processing, run_algorithm, processing_history, ask_user
  requires: propose_processing, describe_algorithm
  risk: change
  trust: builtin
---

# Satellite imagery and vegetation index

1. Establish the work area, dates and intended product. If suitable bands are not already in the project, search_imagery
   over that area on an enabled STAC catalogue. Read the scene identifier, acquisition time, declared cloud cover and
   available assets. Prefer the metadata's `footprint_relation` when known, then `extent_relation` for the catalogue
   rectangle. Search results put the scenes with a covering footprint first and keep catalogue order for equivalent
   coverage. Inspect the dates, cloud cover and assets of those scenes. For partial or outside coverage, look for a
   scene covering the area or propose a mosaic. Give the relevant changes in date, resolution or coverage before
   proposing a replacement. A footprint and scene-wide cloud cover describe the scene. Check valid pixels separately.
   The `catalogue_only` list contains matching references without a compatible raster URL. Copernicus Data Space
   (`copernicus_dataspace`) can list Sentinel-2 scenes whose JPEG 2000 bands require separate authenticated access.
   Use `earth_search` as the ID of the Earth Search catalogue. For acquisition, use
   compatible URLs from `datasets`, or search another enabled catalogue for the same area and period.
   When the request names an enabled backup catalogue, set `fallback_platform` in the same search. If none of the
   primary scenes provides a compatible raster, the tool checks the backup with the same criteria. Keep the primary
   references and explain any differences you find in the returned scene. `requested_bbox` is the area sent to the
   catalogue. If the fallback is `unavailable`, give the primary references and report that scene availability
   on the fallback remains unknown. `primary_reason` describes the first catalogue. Omit `verify_assets` during search.
2. For NDVI, use the red and near-infrared reflectance bands of the same acquisition. Inspect the assets before add_layer.
   A rendered RGB image is for display. If a band is absent, choose another suitable scene or ask for the correct band.
   For an explicit readability check, call `search_imagery` again with `verify_assets` containing the exact red and
   near-infrared GeoTIFF URLs, the same catalogue that returned the assets, and the original `bbox` or `area`.
   For an NDVI pair, select the two resources named `red` and `nir` by their `format` field.
   With a fallback, use the catalogue named in `fallback.platform`. The check samples the files before any import.
   Read the observed grid alignment, file bounds and number of common valid pixels. Keep the sample distinct from
   full coverage and reflectance calibration. A missing or unreadable sample leaves the inputs to verify.
   Preserve the source record. Compare the scale, offset and offset-applied flag in each asset with its product
   documentation and the values QGIS reads. An Earth Search asset can declare a nonzero offset although its COG was
   already corrected. An offset-applied flag of false has also been reported on corrected assets. Confirm the
   conversion for the actual bands before adding an offset. Ask for calibrated bands or verification if unresolved.
3. Use describe_layer to establish the actual layer names, band numbers, CRS and extent. Check that the input pixels
   cover the area on a common grid. If the grids differ, offer an explicit alignment step and state the target grid and
   resampling. Use nearest-neighbour for categorical masks. Do not mix bands from different dates or confuse NoData with 0.
4. Inspect filtermate:ndvi with describe_algorithm. It accepts RED and NIR raster IDs, one-based RED_BAND and NIR_BAND,
   and an optional EXTENT for the work area. Supply RED_SCALE, RED_OFFSET, NIR_SCALE and NIR_OFFSET only for a
   verified conversion of the actual QGIS pixel values. Each reflectance equals pixel value times scale plus offset.
   The defaults of 1 and 0 preserve values already in reflectance. It applies (NIR − red) / (NIR + red) and preserves NoData.
   Prepare the calculation with propose_processing when the user asks for a proposal. Keep the output grid and validity
   rules visible, and use the registered tool and the active mode for execution.
5. After a successful run, use processing_history for the result evidence. Name the scene or supplied layers, their
   dates and band numbers, the output resolution and area, and how NoData, zero denominators and any mask were handled.
   Report a clipped requested extent and the valid-pixel count. Distinguish an exact census from sampled windows.
   Say which observations were checked. If alignment, reflectance calibration or masking could not be established,
   identify that uncertainty before comparing areas or dates.
