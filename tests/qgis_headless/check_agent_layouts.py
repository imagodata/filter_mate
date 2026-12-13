"""Print layouts of the agent in a real (headless) QGIS: what describe_layout reads, the export as PDF, PNG, JPG,
SVG and TIFF (georeferenced or not), the atlas over a filtered layer and its export, and the undo of the turn.

    docker run --rm -v "$PWD":/src -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_agent_layouts.py

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import json
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (  # noqa: E402
    QgsApplication, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant  # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {str(detail)[:400]}" if not condition else ""))


def refused(call):
    try:
        call()
    except ValueError:
        return True
    return False


def make_layer(path):
    fields = QgsFields()
    fields.append(QgsField("nom", QVariant.String))
    fields.append(QgsField("dept", QVariant.String))
    fields.append(QgsField("pop", QVariant.Int))
    memory = QgsVectorLayer("Polygon?crs=EPSG:2154", "memory", "memory")
    memory.dataProvider().addAttributes(fields.toList())
    memory.updateFields()
    features = []
    for index in range(12):
        feature = QgsFeature(memory.fields())
        x, y = 600000 + (index % 4) * 5000, 6280000 + (index // 4) * 5000
        feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(x, y, x + 4000, y + 4000)))
        feature.setAttributes([f"Commune {index + 1:02d}", "31" if index < 7 else "32", 100 * (index + 1)])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV2(memory, path, QgsProject.instance().transformContext(), options)


def check_layout_sources(work, original_path):
    from qgis.core import QgsLayoutItemMap, QgsLayoutObject, QgsProperty
    from filter_mate.adapters.agent import source_metadata
    from filter_mate.adapters.public_api import layouts
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.filtermate_api.agent_tools import build_handlers

    project = QgsProject.instance()
    accessed = '2026-12-13T04:30:00+00:00'

    def sourced(name):
        layer = QgsVectorLayer(original_path, name, 'ogr')
        project.addMapLayer(layer)
        source_metadata.keep(layer, [{'id': name, 'accessed': accessed, 'service': 'ckan', 'platform': 'test',
                                      'page': f'https://example.org/{name}?session=private', 'source': original_path,
                                      'metadata': {'licence': 'CC-BY-4.0', 'requested_bbox': [1, 43, 2, 44]}}])
        return layer

    old, red, blue, data, cover = [sourced(name) for name in ('old', 'atlas-red', 'atlas-blue', 'table-data', 'coverage')]
    output = Path(work) / 'source-exports' / 'maps'
    output.mkdir(parents=True)
    layouts.create_layout('Sourced map', layers=[old.id()], legend=False)
    layout = project.layoutManager().layoutByName('Sourced map')
    main_map = next(item for item in layout.items() if isinstance(item, QgsLayoutItemMap))
    main_map.setLayers([red])
    main_map.setKeepLayerSet(True)
    hidden = QgsLayoutItemMap(layout)
    layout.addLayoutItem(hidden)
    hidden.setLayers([old])
    hidden.setKeepLayerSet(True)
    hidden.setExcludeFromExports(True)
    layouts.edit_layout('Sourced map', [{'do': 'add_table', 'layer': data.id(), 'columns': ['nom'], 'max_rows': 3}])

    reserved = output / 'Sourced map.pdf.sources.json'
    reserved.write_text('existing manifest', encoding='utf-8')
    accessor = QGISFilterMateAccessor(FilterMatePublicAPI(None), None)
    executor = ToolExecutor(chat_tools(), build_handlers(accessor, output.parent))
    result = executor.execute(ToolCallPart('sources', 'export_layout', {
        'name': 'Sourced map', 'subfolder': 'maps', 'format': 'pdf', 'dpi': 72}))
    check('tool: the map export returns its companion file', not result.is_error, result.content)
    answer = json.loads(result.content)
    sidecar = output / answer['sources_file']
    text = sidecar.read_text(encoding='utf-8')
    manifest = json.loads(text)
    sources = {row['layer']: row for row in manifest['layers']}
    source, = sources['atlas-red']['sources']
    check('layout export: effective map and table sources, without excluded or replaced layers',
          {name: row['roles'] for name, row in sources.items()} == {'atlas-red': ['map'], 'table-data': ['attribute_table']}
          and source['id'] == 'atlas-red' and source['accessed'] == accessed
          and source['metadata']['licence'] == 'CC-BY-4.0' and source['metadata']['requested_bbox'] == [1, 43, 2, 44]
          and source['page'] == 'https://example.org/atlas-red' and 'session=private' not in text
          and json.dumps(work)[1:-1] not in text and 'note' not in answer, manifest)
    check('layout export: portable companion names and a pre-existing companion stays intact',
          answer['path'] == 'Sourced map_2.pdf' and answer['sources_file'] == 'Sourced map_2.pdf.sources.json'
          and manifest['files'] == [answer['path']] and (output / answer['path']).read_bytes().startswith(b'%PDF')
          and reserved.read_text(encoding='utf-8') == 'existing manifest', answer)

    layouts.set_atlas('Sourced map', cover.id(), filter_expression='"pop" IN (100, 800)')
    layout.atlas().setHideCoverage(True)
    prop = getattr(QgsLayoutObject, 'DataDefinedProperty', QgsLayoutObject).MapLayers
    main_map.dataDefinedProperties().setProperty(prop, QgsProperty.fromExpression(
        'if("dept" = \'31\', \'atlas-red\', \'atlas-blue\')'))
    atlas = layouts.export_layout('Sourced map', str(output), 'pdf', dpi=72, atlas=True, single_file=False)
    rows = json.loads(Path(atlas['sources_file']).read_text(encoding='utf-8'))
    check('atlas: the manifest follows per-feature map layers and identifies the hidden coverage role',
          {row['layer']: row['roles'] for row in rows['layers']} == {
              'atlas-red': ['map'], 'atlas-blue': ['map'], 'table-data': ['attribute_table'], 'coverage': ['atlas_coverage']}
          and rows['files'] == sorted(path.name for path in Path(atlas['path']).glob('*.pdf'))
          and atlas['pages'] == atlas['files'] == 2 and 'note' not in atlas, (atlas, rows))


def main():
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import layouts
    from filter_mate.core.agent.messages import ToolCallPart
    work = tempfile.mkdtemp()
    path = os.path.join(work, "communes.gpkg")
    make_layer(path)
    layer = QgsVectorLayer(path, "communes", "ogr")
    project = QgsProject.instance()
    project.addMapLayer(layer)
    project.setCrs(layer.crs())
    check("fixture valid", layer.isValid() and layer.featureCount() == 12)

    layouts.create_layout("Carte", title="Communes", extent_layer="communes")
    listed = layouts.describe_layout("")
    check("describe: without a name, the layouts and the templates", "Carte" in listed["layouts"] and
          isinstance(listed["templates"], list), listed)
    read = layouts.describe_layout("Carte")
    kinds = sorted(item["type"] for item in read["items"])
    page = {"page": 1, "width_mm": 297.0, "height_mm": 210.0}
    check("describe: the page in mm and its items", read["pages"] == [page]
          and kinds == ["legend", "map", "picture", "scale_bar", "text"], read)
    map_row = next(item for item in read["items"] if item["type"] == "map")
    check("describe: a map with its place, size and scale", map_row["x_mm"] == 10.0 and map_row["width_mm"] == 277.0
          and "scale" in map_row and map_row["ref"], map_row)  # QGIS 3.22: None until the map is drawn
    check("describe: refuses an unknown layout", refused(lambda: layouts.describe_layout("nope")))

    # --- formats
    folder = os.path.join(work, "out")
    formats = [("pdf", b"%PDF"), ("png", b"\x89PNG"), ("jpg", b"\xff\xd8\xff"), ("svg", b"<?xml")]
    if layouts.tiff_available():
        formats.append(("tif", (b"II*\x00", b"MM\x00*")))
    else:
        check("export: tif refused where Qt has no TIFF plugin", refused(
            lambda: layouts.export_layout("Carte", folder, "tif")))
    for file_format, magic in formats:
        answer = layouts.export_layout("Carte", folder, file_format, dpi=96)
        head = open(answer["path"], "rb").read(5)
        wanted = magic if isinstance(magic, tuple) else (magic,)
        check(f"export {file_format}", answer["bytes"] > 1000 and any(head.startswith(item) for item in wanted),
              (answer, head))
    world = {".pgw", ".jgw", ".tfw", ".wld"}
    found = {os.path.splitext(name)[1] for name in os.listdir(folder)}
    check("export: an image with a map has its world file", found & world, sorted(found))
    plain = os.path.join(work, "plain")
    layouts.export_layout("Carte", plain, "png", dpi=96, georeference=False)
    check("export: georeference false writes no world file",
          not {os.path.splitext(name)[1] for name in os.listdir(plain)} & world, os.listdir(plain))
    check("export: refuses a format", refused(lambda: layouts.export_layout("Carte", folder, "bmp")))

    # --- atlas over the layer as filtered
    layer.setSubsetString("\"dept\" = '31'")
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("a1", "set_atlas", {"layout": "Carte"}))
    answer = layouts.set_atlas("Carte", "communes", page_name="\"nom\"", sort_by="\"pop\"", descending=True)
    check("atlas: one page per feature of the filtered layer", answer["pages"] == 7 and answer["atlas"] and
          answer["maps"] and "note" in answer, answer)
    narrowed = layouts.set_atlas("Carte", "communes", filter_expression="\"pop\" > 300", page_name="\"nom\"")
    check("atlas: its filter narrows it without touching the layer", narrowed["pages"] == 4 and
          layer.subsetString() == "\"dept\" = '31'", narrowed)
    described = layouts.describe_layout("Carte")
    check("describe: the atlas and the map it drives", described.get("atlas", {}).get("pages") == 4 and
          described["atlas"]["maps"] and any(item.get("atlas_driven") for item in described["items"]),
          described.get("atlas"))
    for call, label in ((lambda: layouts.set_atlas("Carte", "nope"), "an unknown layer"),
                        (lambda: layouts.set_atlas("Carte", "communes", page_name="\"nom\" ||"), "a broken expression"),
                        (lambda: layouts.set_atlas("Carte", "communes", map_mode="zoom"), "an unknown mode"),
                        (lambda: layouts.set_atlas("Carte", "communes", maps=["nope"]), "an unknown map")):
        check(f"atlas: refuses {label}", refused(call))
    single = layouts.export_layout("Carte", folder, "pdf", dpi=72, atlas=True)
    check("atlas: one PDF of every page in a new folder", single["files"] == 1 and single["pages"] == 4 and
          os.path.isdir(single["path"]) and single["path"].endswith("Carte_atlas"), single)
    pngs = layouts.export_layout("Carte", folder, "png", dpi=72, atlas=True)
    check("atlas: one image per feature, in another new folder", pngs["files"] >= 4 and
          pngs["path"].endswith("Carte_atlas_2") and
          len([name for name in os.listdir(pngs["path"]) if name.endswith(".png")]) == 4, pngs)
    named = layouts.set_atlas("Carte", "communes", filter_expression="\"pop\" > 300", file_name="\"nom\"")
    pdfs = layouts.export_layout("Carte", folder, "pdf", dpi=72, atlas=True, single_file=False)
    check("atlas: one PDF per feature, named by file_name", named["pages"] == 4 and pdfs["files"] == 4 and
          "Commune 07.pdf" in os.listdir(pdfs["path"]), os.listdir(pdfs["path"]))
    saved = layouts.MAX_ATLAS_PAGES
    layouts.MAX_ATLAS_PAGES = 2
    check("atlas: refuses more pages than the bound", refused(
        lambda: layouts.export_layout("Carte", folder, "pdf", atlas=True)))
    layouts.MAX_ATLAS_PAGES = saved

    effects = recorder.finish()
    check("atlas: the turn keeps the layout before and after", [effect[0] for effect in effects] == ["layout_state"],
          [effect[0] for effect in effects])
    done, left = apply_effects(effects, undo=True)
    back = project.layoutManager().layoutByName("Carte")
    check("atlas: undo puts the layout back without it", not left and back is not None and
          not back.atlas().enabled(), (done, left))
    done, left = apply_effects(effects, undo=False)
    again = project.layoutManager().layoutByName("Carte")
    check("atlas: redo brings it back", not left and again.atlas().enabled() and
          again.atlas().coverageLayer() is not None and again.atlas().coverageLayer().id() == layer.id(), (done, left))
    # --- edit_layout, all or nothing, undone with the turn
    again.atlas().setEnabled(True)
    main_ref = next(item["ref"] for item in layouts.describe_layout("Carte")["items"] if item["type"] == "map")
    before_count = len(layouts.describe_layout("Carte")["items"])
    refused_all = refused(lambda: layouts.edit_layout("Carte", [
        {"do": "add_text", "text": "x"}, {"do": "remove", "ref": "nope"}]))
    check("edit: a change refused leaves the layout as it was", refused_all and
          len(layouts.describe_layout("Carte")["items"]) == before_count)
    layout_now = project.layoutManager().layoutByName("Carte")
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("e1", "edit_layout", {"layout": "Carte"}))
    edited = layouts.edit_layout("Carte", [
        {"do": "add_text", "text": "Commune : [% \"nom\" %]", "font_size": 16, "x": 20, "y": 30, "width": 120,
         "height": 10},
        {"do": "add_map", "overview_of": main_ref, "x": 217, "y": 24, "width": 70, "height": 50},
        {"do": "add_table", "layer": "communes", "columns": ["nom", "pop"], "max_rows": 5, "x": 20, "y": 150,
         "width": 100, "height": 40},
        {"do": "add_shape", "x": 5, "y": 5, "width": 10, "height": 10},
        {"do": "add_page"}])
    kinds = [item["type"] for item in layouts.describe_layout("Carte")["items"]]
    check("edit: text, map of situation, table, frame and page added", [row["do"] for row in edited["done"]] == [
        "add_text", "add_map", "add_table", "add_shape", "add_page"] and edited["pages"] == 2 and
        kinds.count("map") == 2 and "table" in kinds and "shape" in kinds, (edited, kinds))
    overview = [item for item in layout_now.items() if type(item).__name__ == "QgsLayoutItemMap"
                and item.overviews().size() > 0] if layout_now is project.layoutManager().layoutByName("Carte") else []
    check("edit: the map of situation shows the frame of the main map", len(overview) == 1)
    text_ref, shape_ref = edited["done"][0]["ref"], edited["done"][3]["ref"]
    moved = layouts.edit_layout("Carte", [
        {"do": "move", "ref": text_ref, "x": 40, "y": 15, "page": 2},
        {"do": "set_text", "ref": text_ref, "text": "Atlas des communes"},
        {"do": "set_map", "ref": main_ref, "scale": 50000},
        {"do": "remove", "ref": shape_ref}])
    rows = {item["ref"]: item for item in layouts.describe_layout("Carte")["items"]}
    check("edit: moved to page 2, its text set, the map at 1:50 000, the frame removed",
          rows[text_ref]["page"] == 2 and rows[text_ref]["x_mm"] == 40.0 and
          rows[text_ref]["text"] == "Atlas des communes" and shape_ref not in rows and
          rows[main_ref]["scale"] == 50000, (moved, rows.get(text_ref), rows.get(main_ref)))
    effects = recorder.finish()
    check("edit: the turn keeps the layout before and after", [effect[0] for effect in effects] == ["layout_state"])
    done, left = apply_effects(effects, undo=True)
    check("edit: undo takes every change back", not left and
          len(layouts.describe_layout("Carte")["items"]) == before_count, (done, left))
    apply_effects(effects, undo=False)
    check("edit: redo brings them back", len(layouts.describe_layout("Carte")["pages"]) == 2)
    done, left = apply_effects(effects, undo=True)
    check("edit: undo again after a redo", not left and len(layouts.describe_layout("Carte")["pages"]) == 1,
          (done, left))
    apply_effects(effects, undo=False)
    # A change of the user in the designer after the turn: its undo leaves the layout as the user made it.
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("e2", "edit_layout", {"layout": "Carte"}))
    added = layouts.edit_layout("Carte", [{"do": "add_shape", "x": 40, "y": 40, "width": 5, "height": 5}])
    effects = recorder.finish()
    from qgis.core import QgsLayoutPoint
    shape = layouts._item_by_ref(project.layoutManager().layoutByName("Carte"), added["done"][0]["ref"])
    shape.attemptMove(QgsLayoutPoint(80, 80, layouts._mm()))
    done, left = apply_effects(effects, undo=True)
    check("undo: a layout changed by the user since is left as it is, and said", left == ["Carte"] and
          added["done"][0]["ref"] in {item["ref"] for item in layouts.describe_layout("Carte")["items"]},
          (done, left))

    # --- a template of the profile
    from qgis.core import QgsReadWriteContext
    folder_templates = os.path.join(QgsApplication.qgisSettingsDirPath(), "composer_templates")
    os.makedirs(folder_templates, exist_ok=True)
    project.layoutManager().layoutByName("Carte").saveAsTemplate(
        os.path.join(folder_templates, "Modele communes.qpt"), QgsReadWriteContext())
    check("template: listed", "Modele communes" in layouts.describe_layout("")["templates"],
          layouts.describe_layout("")["templates"])
    made = layouts.create_layout("Depuis modele", template="Modele communes", extent_layer="communes")
    from_template = layouts.describe_layout("Depuis modele")
    check("template: a layout made from it, its pages and items", len(from_template["pages"]) == 2 and
          "table" in made["items"] and made["extent_from"] == "layer", made)
    check("template: refuses an unknown one", refused(lambda: layouts.create_layout("x", template="nope")))

    # --- 2026-11-22 review: names and expressions of the model stay where they belong
    escape = os.path.join(work, "escape")
    os.makedirs(escape)
    escape_expression = Path(escape).as_posix().replace("'", "''")
    filename_expression = f"'{escape_expression}/evil_' || @atlas_featurenumber"
    layouts.set_atlas("Carte", "communes", file_name=filename_expression)
    sandboxed = layouts.export_layout("Carte", folder, "png", dpi=72, atlas=True)
    check("atlas: a file name with a path stays in the folder of the atlas",
          not os.listdir(escape) and sandboxed["files"] >= 1, (os.listdir(escape), sandboxed))
    check("atlas: the export leaves the file name of the layout as it was",
          project.layoutManager().layoutByName("Carte").atlas().filenameExpression() == filename_expression)
    for call, label in ((lambda: layouts.set_atlas("Carte", "communes", filter_expression="env('HOME') <> ''"),
                         "env() in a filter"),
                        (lambda: layouts.set_atlas("Carte", "communes", page_name="eval('1')"), "eval() in a name"),
                        (lambda: layouts.edit_layout("Carte", [{"do": "add_text", "text": "[% env('HOME') %]"}]),
                         "env() in a text"),
                        (lambda: layouts.create_layout("Titre", title="[% env('HOME') %]"), "env() in a title")):
        check(f"refuses {label}", refused(call))
    current = project.layoutManager().layoutByName("Carte")
    refused(lambda: layouts.edit_layout("Carte", [{"do": "remove", "ref": "nope"}]))
    check("edit: a change refused before any other keeps the same layout object (its designer stays open)",
          project.layoutManager().layoutByName("Carte") is current)
    tables_before = len(project.layoutManager().layoutByName("Carte").multiFrames())
    table = layouts.edit_layout("Carte", [{"do": "add_table", "layer": "communes", "columns": "nom"}])
    table_ref = table["done"][0]["ref"]
    layouts.edit_layout("Carte", [{"do": "remove", "ref": table_ref}])
    refs = {item["ref"] for item in layouts.describe_layout("Carte")["items"]}
    check("edit: a table removed is gone from the page, frames and all (one column given as text)",
          table_ref not in refs and len(project.layoutManager().layoutByName("Carte").multiFrames()) ==
          tables_before, (table_ref, refs))
    from filter_mate.adapters.public_api import charts as layout_charts
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="40"><rect width="64" height="40"/></svg>'
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("u1", "add_chart_to_layout", {"chart_id": "c1", "layout": "Carte"}))
    layout_charts.add_to_layout("Carte", svg, {"kind": "bar", "title": "t"}, 0.625)
    recorder.before_call(ToolCallPart("u2", "set_atlas", {"layout": "Carte"}), 1)
    layouts.set_atlas("Carte", "communes", page_name="\"nom\"")
    effects = recorder.finish()
    apply_effects(effects, undo=True)
    charts_left = [item for item in project.layoutManager().layoutByName("Carte").items()
                   if hasattr(item, "customProperty") and item.customProperty("filtermate/chart")]
    check("undo: a chart and an atlas of one turn both go", not charts_left, [effect[0] for effect in effects])
    apply_effects(effects, undo=False)

    off = layouts.set_atlas("Carte", enabled=False)
    check("atlas: turned off", off == {"layout": "Carte", "atlas": False} and
          not project.layoutManager().layoutByName("Carte").atlas().enabled(), off)
    check("export: an atlas turned off is refused", refused(lambda: layouts.export_layout("Carte", folder, atlas=True)))

    # --- audit of 2026-11-24 (lot 6): created layouts undone by fingerprint, empty atlas names, HTML texts.
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart("n1", "create_layout", {"layout": "Brouillon"}))
    layouts.create_layout("Brouillon", title="Brouillon", extent_layer="communes")
    outline = layouts._map_of(project.layoutManager().layoutByName("Brouillon")).extent()
    check("a new layout has a valid map extent even after atlas exports",
          math.isfinite(outline.width()) and math.isfinite(outline.height()) and outline.contains(layer.extent()), outline)
    effects = recorder.finish()
    check("a created layout is an effect of the turn", [effect[0] for effect in effects] == ["layout"],
          [effect[0] for effect in effects])
    done, left = apply_effects(effects, undo=True)
    check("undo: a layout the turn made and nobody touched goes",
          not left and project.layoutManager().layoutByName("Brouillon") is None, (done, left))
    apply_effects(effects, undo=False)
    check("redo: a layout taken away comes back",
          project.layoutManager().layoutByName("Brouillon") is not None)
    from qgis.core import QgsLayoutItemLabel
    touched = project.layoutManager().layoutByName("Brouillon")
    heading = next(item for item in touched.items() if isinstance(item, QgsLayoutItemLabel))
    layouts.edit_layout("Brouillon", [{"do": "set_text", "ref": layouts.item_ref(heading),
                                       "text": "Brouillon", "font_size": 14}])
    done, left = apply_effects(effects, undo=True)
    check("undo: a font changed by the user protects the layout even with the same label text",
          not done and left == ["Brouillon"] and project.layoutManager().layoutByName("Brouillon") is not None, (done, left))
    heading = next(item for item in project.layoutManager().layoutByName("Brouillon").items()
                   if isinstance(item, QgsLayoutItemLabel))
    layouts.edit_layout("Brouillon", [{"do": "set_text", "ref": layouts.item_ref(heading),
                                       "text": "retouché en atelier", "font_size": 20}])
    done, left = apply_effects(effects, undo=True)
    check("undo: a layout the user retouched stays, and is said",
          left == ["Brouillon"] and project.layoutManager().layoutByName("Brouillon") is not None, (done, left))

    layouts.set_atlas("Carte", "communes", filter_expression="\"pop\" > 300",
                      file_name="if(\"pop\" > 1000000, \"nom\", '')")
    empties = layouts.export_layout("Carte", folder, "pdf", dpi=72, atlas=True, single_file=False)
    listed = sorted(os.listdir(empties["path"]))
    check("atlas: a page with an empty file name stays in the folder, counted",
          empties["files"] == empties["pages"] == 4
          and listed == [f"Carte_{number:03d}.pdf" for number in range(1, 5)], (empties, listed))

    html_label = next(item for item in project.layoutManager().layoutByName("Carte").items()
                      if isinstance(item, QgsLayoutItemLabel))
    ModeHtml = getattr(QgsLayoutItemLabel, "ModeHtml",
                       getattr(getattr(QgsLayoutItemLabel, "Mode", None), "ModeHtml", 1))
    html_label.setMode(ModeHtml)
    check("the bench label is in HTML mode", html_label.mode() == ModeHtml, html_label.mode())
    layouts.edit_layout("Carte", [{"do": "set_text", "ref": layouts.item_ref(html_label),
                                   "text": "<script>alert(1)</script>Suite [% \"nom\" %]"}])
    stored = html_label.text()
    check("set_text on an HTML label: scripts show literally, expressions still evaluate",
          "<script" not in stored and '[% "nom" %]' in stored, stored[:160])
    check_layout_sources(work, path)


if __name__ == "__main__":
    app = QgsApplication([b"check_agent_layouts"], False)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    os.symlink(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    print(f"QGIS {__import__('qgis.core').core.Qgis.QGIS_VERSION}, Python {sys.version.split()[0]}")
    main()
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed")
    sys.stdout.flush()
    os._exit(1 if failed else 0)
