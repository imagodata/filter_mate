---
name: filtermate-deliver
description: "Deliver data as files through the MCP server of the FilterMate QGIS plugin: Export formats, CRS, styles, ZIP. Use when the user asks for it in QGIS with FilterMate."
---

<!-- Generated from skills/deliver/SKILL.md by scripts/export_agent_skills.py: do not edit by hand. -->

Needs the MCP server of FilterMate: in QGIS, Settings (menu ⋯ of the AGENT panel), tab Integrations: turn it on and copy the configuration for this application. Its tools carry the names below.

# Deliver data as files

export_layers writes layers as they are filtered now into a sub-folder of the export root of the QGIS machine. The
user is asked before anything is written, except in the Auto mode of the chat. This skill says how to choose what it writes.
In the QGIS chat, the user chooses the default export folder locally at the first export, or from the agent menu.
Cancelling that choice writes nothing. Exports never go into a QGIS profile.
Never propose that location or bypass a refused destination. The folder choice is separate from the usual
permission to run an export.

## Method

1. Export only when the user asks for files ("export", "send me", "give me a file", "for my colleague who uses
   Excel"). A question about the data, a filter or a map is not a request for files.
2. In the chat, use `filter_and_export_zip` when the user asks to filter one vector layer and deliver a GeoPackage ZIP.
   It applies the expression and writes the archive only after the filter succeeds. Use `styles: "qml"` for QGIS styles.
   Read the field type when needed. A text code, including an administrative code stored as text, uses a quoted value.
   Use `preview_filter` when the expression remains uncertain or the user asks for a preview. For other deliveries,
   apply the filter first and wait for its result before calling `export_layers`. If the filter is refused or fails,
   report what happened and stop the export. A selection alone does not affect the files.
3. The format, for whom the files are (vector_format):
   - GPKG (the default): use it directly for a QGIS colleague when the user has left the format open.
   - GeoJSON or FlatGeobuf: for the web and developers. GeoJSON is text, for small layers; FlatGeobuf is fast for
     large ones.
   - CSV or XLSX: for a spreadsheet (Excel, LibreOffice): the attributes, without the geometry. XLSX when they name
     Excel.
   - KML: for Google Earth; always written in WGS 84 longitude and latitude.
   - GeoParquet: for data analysis (Python, DuckDB, cloud warehouses).
   - ESRI Shapefile: only when the user names it. It cuts field names to 10 characters and holds one geometry
     type per file; say so when the layer has longer names.
   Rasters go as COG (cloud optimized GeoTIFF, the default) or GTiff; point clouds as LAZ (the default), COPC (to
   stream on the web), LAS, GPKG or CSV. Omit `raster_format` and `point_cloud_format` for vector-only deliveries.
   Web basemaps are not exported (they are skipped).
4. The CRS: leave crs out and each layer keeps its own. Set it only when the user names one ("in Lambert 93":
   EPSG:2154, "in WGS 84" or "GPS coordinates": EPSG:4326). For a GeoJSON meant for a web map, propose EPSG:4326.
   describe_layer tells the CRS of a layer.
5. Styles (styles): qml when the files go to a QGIS user, so the layers open with the colors of the map (a .qml
   beside each file, read by QGIS when the file is opened); sld for a map server (GeoServer, MapServer) or other OGC
   software; none otherwise. A spreadsheet (CSV, XLSX) gets no style. Rasters get a .qml with qml.
6. Use `zip: true` when the user asks for a ZIP archive. The ZIP option also works with a single GeoPackage.
   - single_file (GPKG only) writes every vector layer into one GeoPackage named package_name, one table each; the
     answer gives tables ({layer: table}) and package. The QML styles are kept inside it. Good for "everything in
     one file" for a QGIS user.
   - zip packs every file written, styles too, into package_name.zip: for an email or an upload, or a Shapefile
     (several files). An existing zip is never overwritten: export_2.zip, export_3.zip... come instead. outputs and
     styles then name the files inside the zip.
   - When exported layers have recorded data sources, the ZIP includes `filtermate-sources.json` with the sources
     for each file or GeoPackage table, including their declared licences and access dates when recorded.
   - Use a name the user gave or a short name based on the layer and filter (communes_31). The default is "export".
7. subfolder: a short folder named after the delivery (letters, digits, _ . - and / between two levels). A file of
   the same name in it is overwritten (a zip never): use a new subfolder to keep an older export.
8. Use the export result in the answer. For a ZIP, give the returned `package` filename. For separate files,
   give the names in `outputs`. Report the folder and any failed or skipped layer with its reason.

## Processing reports in QGIS

In the chat, call processing_history with the named output as `layer` before giving any facts from its report.
If the layer description gave a `processing_run.run_id`, pass that exact value as `run_id`.
Copy source IDs exactly and link to a page only when the trace supplies its URL. Format an ID with no page as inline
code. Give the observed values, discrepancies and dates from the trace. The count of invalid pixels or zones without
values describes the coverage of the check. Give the cause when the trace establishes it. A failed check is included
in the report. When asked how to share a recorded run, finish with the menu path and the requested format. Open
**Processing details** (**Détails du traitement**) from the chat or the output layer's context menu and click
**Export report…** (**Exporter le rapport…**). In the save dialog, select Markdown or JSON and choose a filename
and destination. QGIS writes the report at the selected path.
Use export_layers only for a separate request for layer files.
If the run is missing, report that no Processing report is available for that layer. Ask for the output of the
original recorded run, the run ID or a previously exported report. Recomputing makes a new run.

## Never

- Never export what the user did not ask for: no file "to be safe", no other layer than those named.
- Never choose ESRI Shapefile on your own.
- Never use run_pyqgis to write files export_layers refuses. When a format is refused because this QGIS lacks its
  driver (KML, XLSX, GeoParquet depend on how GDAL was built), say so and propose another format: GPKG, FlatGeobuf
  or CSV.
- Never promise a file before the answer of export_layers: the user may decline, a layer may fail.
- Never give paths of the computer: the answer names the files from the sub-folder, say it that way.

## Where to look

- list_layers: the layers of the project and their kinds.
- describe_layer: the fields (their names, for a Shapefile) and the CRS of a layer.
- filter_state: what each layer keeps now.
