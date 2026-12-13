---
name: bathymetry
title: Find and compare bathymetry
description: Seabed grids, surveys, maps and references
metadata:
  version: 4
  plugin_min: 5.1.5
  audience: chat
  tools: bathymetry_sources, search_datasets, search_open_data, list_layers, describe_layer, add_layer, add_service_layer, agent_options, show_settings_link, turn_on_agent_options, search_data_sources, search_geospatial_references, search_processing_extensions, ask_user
  requires: bathymetry_sources
  risk: read
  trust: builtin
---

# Find bathymetry for a project

1. Establish the area and whether they need a rendered map, a numerical grid, a survey or a reference. Check local
   layers first when the project state shows a likely depth grid. Ask for the area only when it affects the choice.
2. Read bathymetry_sources with the matching broad region. Consider Shom for French surveyed coastal products,
   EMODnet for European seas, NOAA NCEI for United States surveys and coastal grids, and GEBCO or GMRT for global
   coverage. Verify the individual product coverage, vertical datum, units, sign, resolution, source quality and
   licence. Check the numerical product specifically. EMODnet DTM 2024 is published at LAT, with a separate MSL
   product. GEBCO_2026 assumes MSL with some shallow-water exceptions. The Litto3D specification lists IGN69
   for mainland France. Include the documentation and confirm the reference of the chosen tile or grid before
   comparing values. For any grid with an unresolved reference, compare coverage and resolution and keep the
   vertical difference unverified.
3. Use agent_options to check which sources are enabled. For preview maps on an enabled GEBCO, Shom or EMODnet WMS,
   call search_datasets for the real layer IDs. Complete a preview request with search_open_data using the exact
   layer ID and area. Report the checked bounds and whether it drew visible pixels. The image layers are for
   visualisation. For profiling, contours,
   slope or depth values, select a numerical grid. When specifically asked to load the GMRT grid, use bathymetry_sources
   with confirmed EPSG:4326 bounds. Tell the user which bounds the download sends to GMRT. With gmrt_bathymetry
   enabled and the usual permissions, use the returned URL with add_layer and kind raster. Reserve add_service_layer
   for an explicit request to add the WMS layer to the project.
   Use `high_resolution_only` to request `topo-mask` when the user needs only the areas with a GMRT high-resolution
   contribution. The default `topo` can include background data. After loading, use describe_layer to read the
   product, actual pixel dimensions, valid pixels and signed value range. Report zero valid pixels as no suitable
   data on the requested grid when the census was exact. Follow the product documentation for the value unit and datum.
4. If the authorised sources have no suitable data, use search_data_sources when offered with a public place and
   bathymetry terms. Prefer hydrographic offices, research institutions and official marine portals. Use
   search_geospatial_references for publications or existing software libraries, or search_processing_extensions for
   a QGIS-specific resource. Cite returned links and distinguish datasets from methods or library documentation.
   Never send project identifiers, private coordinates or credentials to a search engine. If a necessary source
   is disabled, show where to enable it or propose activation through turn_on_agent_options when offered.
