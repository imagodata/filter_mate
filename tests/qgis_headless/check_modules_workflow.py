"""Custom tab rows on real QGIS/Qt. Run with python3 in a qgis/qgis image.

    docker run --rm --init -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_modules_workflow.py

The widgets of a panel, the agent's tools and the passes of field widgets. A spatial filter runs on FILTERING's
native engine, which needs the plugin and its dock: check_panel_spatial_filter.py checks those passes.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_modules_workflow_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, QTimer  # noqa: E402

RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} modules workflow: {label}"
          + (f"  -- {str(detail)[:300]}" if not condition and detail != "" else ""), flush=True)


def wait(ms=600):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def apply_pass(tab, project=None):
    """Filtrer of a panel of field widgets: a pass (panel_pass.PanelPass) that ends before start() returns.

    The spatial filters run on FILTERING's native engine, which needs the plugin: check_panel_spatial_filter.py.
    """
    from filter_mate.adapters.modules.panel_pass import PanelPass

    reports = []
    started = PanelPass(tab, project=project or QgsProject.instance(), launch=lambda *_args: False,
                        environment=dict, on_done=reports.append).start()
    assert started and len(reports) == 1, "a pass of field widgets is over when it starts"
    return reports[0]


def main():
    from filter_mate.adapters.modules import rows, store
    from filter_mate.core.modules import model
    from filter_mate.core.modules.errors import WidgetError
    from filter_mate.ui.widgets.spatial_row import SpatialRow

    project = QgsProject.instance()
    path = WORK / "zones.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [n, 0]},
         "properties": {"id": n, "name": f"zone {n:04d}", "n": n}} for n in range(1205)]}))
    source = QgsVectorLayer(str(path), "Zones", "ogr")
    target_path = WORK / "targets.geojson"
    target_path.write_bytes(path.read_bytes())
    target = QgsVectorLayer(str(target_path), "Targets", "ogr")
    project.addMapLayer(source)
    project.addMapLayer(target)
    source.selectByIds([12])
    tabs = [model.make_module([], "Zones")]
    # The spatial list of 5.1.5 (``cross``) asked for is made a spatial filter choosing several features.
    row = rows.create_row(tabs, "m1", "cross", layer="Zones", targets=["Targets"],
                          centroid_targets=["Targets"], project=project)
    check("cross row resolves keys and targets", row["kind"] == "spatial" and row["mode"] == "multiple_selection"
          and row["key"] == "id" and row["targets"][0]["centroid"])
    check("source keys leave QGIS selection intact", [f["id"] for f in rows.chosen_features(dict(row, chosen=[3, 4]))]
          == [3, 4] and source.selectedFeatureIds() == [12])
    range_row = rows.create_row(tabs, "m1", "range", layer="Targets", field="n")
    tabs = model.with_row(tabs, "m1", range_row)
    try:
        rows.create_row(tabs, "m1", "values", layer="Targets", field="n")
    except WidgetError:
        check("duplicate filtering field refused", True)
    else:
        check("duplicate filtering field refused", False)
    control = SpatialRow(dict(row, chosen=[3, 4]))
    control.show()
    wait()
    # Its line, and since 20/12/2026 the list « Layers to filter » under it, as in FILTERING: two lines (83 px here)
    check("folded picker is compact", not control.control.isVisible() and control.height() < 100, control.height())
    check("stored checks restored", sorted(control.control.getCheckedFeatureIds()) == [3, 4])
    control.selection.click()
    wait()
    listing = control.control.list_widgets[source.id()]
    check("cross list shows source features", listing.count() > 0)
    control.control.filter_le.setText("zone 1204")
    wait(1000)
    check("search reads past first thousand", any(listing.item(n).data(3) == 1204 for n in range(listing.count())))
    control.control.filter_le.clear()
    wait()
    source.setSubsetString('"id" < 10')
    control.refill()
    wait()
    listing = control.control.list_widgets[source.id()]
    check("list follows the source subset", listing.count() > 0
          and all(listing.item(n).data(3) < 10 for n in range(listing.count())))
    check("repopulation retains stored keys", control.widget["chosen"] == [3, 4]
          and sorted(control.control.getCheckedFeatureIds()) == [3, 4])
    chosen = []
    control.changed.connect(chosen.append)
    control.control.setCheckedFeatureIds([5], emit_signal=True)
    wait()
    check("ticking emits stable keys", bool(chosen) and chosen[-1]["chosen"] == [5])
    tabs = model.with_row(tabs, "m1", chosen[-1])
    store.write_modules(tabs)
    project_path = str(WORK / "tabs.qgz")
    project.write(project_path)
    reopened = QgsProject()
    check("project and chosen keys reopen", reopened.read(project_path) and store.read_modules(reopened) == tabs)
    control.close()
    source.setSubsetString("")
    try:
        broken = SpatialRow(dict(row, key="gone", chosen=[3]))
    except KeyError:
        check("a spatial list whose key field is gone opens, and cannot filter", False)
    else:
        check("a spatial list whose key field is gone opens, and cannot filter", not broken.is_valid())
        broken.refill()  # what a change of its layer calls
        check("it stays so when its layer changes", not broken.is_valid())
        broken.close()
    test_layer_values(project)
    test_agent_builds(project)
    test_field_conditions(target)
    test_chart_choices(project)
    test_chart_choices_left_out(project)
    test_chart_choice_follows_the_steps(project)


def test_layer_values(project):
    """What a widget keeps of its layer: the name of its field as the layer spells it, dates as ISO texts."""
    from qgis.core import QgsFeature, QgsVectorFileWriter
    from qgis.PyQt.QtCore import QDate
    from filter_mate.adapters.modules import rows
    from filter_mate.core.modules import model

    memory = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer&field=Name:string&field=day:date", "Sites", "memory")
    features = []
    for n in range(9):
        feature = QgsFeature(memory.fields())
        feature.setAttributes([n, f"site {n % 3}", QDate(2020, 1, 1 + n % 3)])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "sites"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, str(WORK / "sites.gpkg"), project.transformContext(), options)
    stored = QgsVectorLayer(f"{WORK / 'sites.gpkg'}|layername=sites", "Sites stored", "ogr")
    project.addMapLayers([memory, stored])
    for layer in (memory, stored):
        tabs = [model.make_module([], "Sites")]
        named = rows.create_row(tabs, "m1", "values", layer=layer.name(), field="name", project=project)
        check(f"{layer.name()}: a field typed in another case is kept as the layer spells it", named["field"] == "Name")
        tab = dict(tabs[0], rows=[dict(named, chosen=["site 1"])])
        result = apply_pass(tab, project)
        check(f"{layer.name()}: and filters", not result.error and layer.featureCount() == 3)
        layer.setSubsetString("")
        day = rows.create_row(tabs, "m1", "values", layer=layer.name(), field="day", project=project)
        check(f"{layer.name()}: the values of a date field are ISO dates",
              sorted(day["values"]) == ["2020-01-01", "2020-01-02", "2020-01-03"])
        tab = dict(tabs[0], rows=[dict(day, chosen=["2020-01-02"])])
        result = apply_pass(tab, project)
        check(f"{layer.name()}: a chosen date filters its layer", not result.error and layer.featureCount() == 3)
        layer.setSubsetString("")
    project.removeMapLayers([memory.id(), stored.id()])


def test_agent_builds(project):
    """What the agent builds with its tools alone: a panel, a widget of each kind in it, and that panel filters."""
    import types
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY
    from filter_mate.adapters.agent.modules_tools import ModuleTools
    from filter_mate.adapters.modules import store
    from filter_mate.core.agent.tool_executor import ToolFailure

    assets = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer&field=kind:string&field=size:double", "Assets", "memory")
    features = []
    for n in range(12):
        feature = QgsFeature(assets.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(n, 0)))
        feature.setAttributes([n, ("pole", "duct", "cabinet")[n % 3], float(n)])
        features.append(feature)
    assets.dataProvider().addFeatures(features)
    project.addMapLayer(assets)
    kept = store.read_modules()
    store.write_modules([])
    store._RETIRED.clear()  # as in a QGIS just started: a new panel takes no id of the panels put aside
    dock = types.SimpleNamespace(_fm_modules=types.SimpleNamespace(save=store.write_modules))
    tools = ModuleTools(dock, types.SimpleNamespace(name_of=lambda key: None))

    panel = tools.run("create_module", dict(title="Network", layout="groups", place="bottom"))["module"]
    check("agent: a panel is made with the layout asked", panel["id"] == "m1" and panel["layout"] == "groups")
    asked = (("cross", dict(layer="Zones", targets=["Assets"], centroid_targets=["Assets"], display="name",
                            predicates=["Intersect", "Are within"], buffer=25)),
             ("range", dict(layer="Assets", field="size")),
             ("values", dict(layer="Assets", field="kind")),
             ("stat", dict(layer="Assets", field="size", aggregate="sum", title="Total size")),
             ("chart", dict(layer="Assets", field="kind")))
    made = [tools.run("create_widget", dict(arguments, kind=kind, module="network"))["widget"]  # by its title
            for kind, arguments in asked]
    # A spatial list asked for (``cross``, the kind of 5.1.5) is made a spatial filter.
    check("agent: a widget of each kind is made in the panel, and the answer names it",
          [(widget["id"], widget["kind"]) for widget in made] == [
              (f"m1.w{number}", "spatial" if kind == "cross" else kind)
              for number, (kind, _arguments) in enumerate(asked, 1)])
    cross = store.read_modules()[0]["rows"][0]
    check("agent: the options of a spatial list are kept",
          cross["key"] == "id" and cross["expression"] == '"name"'
          and cross["settings"]["geometric_predicates"] == ["Intersect", "Are within"]
          and cross["settings"]["buffer_value"] == 25 and cross["targets"][0]["centroid"] is True, cross)
    top = tools.run("create_widget", dict(kind="stat", layer="Zones", module="m1", position=0))
    check("agent: position places a widget, and the answer names that one",
          top["widget"]["id"] == "m1.w6" and [row["id"] for row in top["module"]["rows"]][0] == "m1.w6")
    changed = tools.run("set_module", dict(module_id="m1", title="Assets by zone", place="top", layout="rows"))["module"]
    check("agent: set_module renames, moves and changes the layout",
          (changed["title"], changed["place"], changed["layout"]) == ("Assets by zone", "top", "rows")
          and len(changed["rows"]) == 6)
    try:
        tools.run("create_widget", dict(kind="range", layer="Assets", field="id", module="Nowhere"))
    except ToolFailure as exc:
        check("agent: an unknown panel is answered the panels there are", "m1 (Assets by zone)" in str(exc))
    else:
        check("agent: an unknown panel is answered the panels there are", False)
    # set_widget (23/12/2026): a widget changed in its place, through the saving of its form (the real one, on a
    # stand-in of the controller that holds what it reads)
    from filter_mate.ui.controllers.modules_controller import ModulesController
    passes = []  # the passes set_widget asks of its panel (24/12/2026), held for the end of the turn
    host = types.SimpleNamespace(_flush_tabs=lambda: None, modules=store.read_modules, save=store.write_modules,
                                 _inline=types.SimpleNamespace(form=lambda row_id: None), _project=project,
                                 _margin=types.SimpleNamespace(near_soon=lambda *given, **said: None),
                                 ask_after_save=lambda before, module_id, hold=False: passes.append((module_id, hold)))
    for name in ("_stands_for", "_prepared_widget", "save_widget"):
        setattr(host, name, getattr(ModulesController, name).__get__(host))
    dock._fm_modules.save_widget = host.save_widget
    order = [row["id"] for row in store.read_modules()[0]["rows"]]
    renamed = tools.run("set_widget", dict(widget_id="m1.w3", title="Kinds"))
    check("agent: set_widget renames a widget in its place",
          renamed["widget"]["title"] == "Kinds" and [row["id"] for row in renamed["module"]["rows"]] == order)
    remade = tools.run("set_widget", dict(widget_id="m1.w2", kind="chart", layer="Assets", field="kind"))
    row = next(row for row in store.read_modules()[0]["rows"] if row["id"] == "m1.w2")
    check("agent: set_widget remakes a widget of another kind in its place",
          remade["widget"]["id"] == "m1.w2" and row["kind"] == "chart" and row["field"] == "kind"
          and [item["id"] for item in store.read_modules()[0]["rows"]] == order, row)
    check("agent: set_widget asks the pass of its panel, for the end of the turn (a rename asks none)",
          passes == [("m1", True)], passes)
    summed = tools.run("set_widget", dict(widget_id="m1.w4", kind="stat", layer="Assets", field="SIZE",
                                          aggregate="sum", scope="extent"))["widget"]
    row = next(row for row in store.read_modules()[0]["rows"] if row["id"] == "m1.w4")
    check("agent: a widget remade to show the same field the same way keeps the title it was given",
          row.get("scope") == "extent" and row["title"] == "Total size" and summed["id"] == "m1.w4", row)
    tools.run("set_widget", dict(widget_id="m1.w4", kind="stat", layer="Assets", field="size", aggregate="mean"))
    row = next(row for row in store.read_modules()[0]["rows"] if row["id"] == "m1.w4")
    check("agent: a widget remade to show its field another way leaves the title that no longer says it",
          row["aggregate"] == "mean" and row["title"] != "Total size", row)
    for arguments, said in ((dict(field="id"), "missing: kind, layer"),
                            (dict(kind="range", layer="Assets", field="id"), "no range on it")):  # an identifier
        before = store.read_modules()
        try:
            tools.run("set_widget", dict(arguments, widget_id="m1.w4"))
        except ToolFailure as exc:
            check(f"agent: set_widget refuses {arguments} and changes nothing",
                  said in str(exc) and store.read_modules() == before, str(exc))
        else:
            check(f"agent: set_widget refuses {arguments} and changes nothing", False)
    # That the panel it built filters once a zone is chosen, and gives the layers back, takes FILTERING's native
    # engine: check_panel_spatial_filter.py (s_agent_panel).
    removed = tools.run("remove_widget", dict(widget_id="m1.w2"))
    check("agent: a widget of a panel is removed by its scoped id",
          [row["id"] for row in removed["module"]["rows"]] == ["m1.w6", "m1.w1", "m1.w3", "m1.w4", "m1.w5"])
    tools.run("remove_module", dict(module_id="Assets by zone"))
    check("agent: a panel is removed by its title", store.read_modules() == [])
    store.write_modules(kept)
    project.removeMapLayer(assets.id())


def test_field_conditions(target):
    """A panel that only adds conditions to a layer: set again they are replaced, taken back they go alone."""
    from filter_mate.adapters.modules import rows, runner
    from filter_mate.core.modules import model

    target.setSubsetString('"id" < 1000')  # FILTERING, a favorite, the user
    tabs = [model.make_module([], "Fields")]
    field = rows.create_row(tabs, "m1", "range", layer="Targets", field="n")
    tab = model.with_row(tabs, "m1", dict(field, low=100, high=200))[0]
    result = apply_pass(tab)
    tab["applied"] = result.applied
    check("a range of two bounds joins the filter the layer had", not result.error and target.featureCount() == 101)
    tab["rows"][0].update(low=50, high=300)
    result = apply_pass(tab)
    tab["applied"] = result.applied
    check("a range widened replaces its two bounds", not result.error and target.featureCount() == 251)
    target.setSubsetString(target.subsetString() + ' AND ("id" <> 60)')  # another panel adds its own condition
    check("a filter another added to is still applied", runner.state_of(tab) == "applied")
    result = runner.unfilter(tab)
    check("unfilter takes back the bounds alone, whatever was added since",
          not result.error and not result.skipped and not result.applied and target.featureCount() == 999)


def test_chart_choices(project):
    """Filtrer takes the choice of a chart (PR 3 of the charts note, spec § 3): categories with NULL and the others,
    the last class of a histogram, two charts and a list of values of one layer, Undo, Redo and Unfilter; in a
    memory layer (QGIS expressions) and in a GeoPackage (SQL)."""
    from qgis.core import QgsFeature, QgsVectorFileWriter
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import rows, runner
    from filter_mate.core.modules import model

    memory = QgsVectorLayer("None?field=id:integer&field=kind:string&field=size:double", "Kinds", "memory")
    features = []
    for n, kind in enumerate(["a", "a", "a", "b", "b", "c", None, "O'Brien"]):
        feature = QgsFeature(memory.fields())
        feature.setAttributes([n, kind, float(n)])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "kinds"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, str(WORK / "kinds.gpkg"), project.transformContext(), options)
    stored = QgsVectorLayer(f"{WORK / 'kinds.gpkg'}|layername=kinds", "Kinds stored", "ogr")
    project.addMapLayers([memory, stored])
    for layer in (memory, stored):
        name = layer.name()
        runner.forget("m1")  # the panels of the steps before had this id: their history is not this one's
        tabs = [model.make_module([], "Charts")]
        kind = rows.create_row(tabs, "m1", "chart", layer=name, field="kind", project=project)
        tabs = model.with_row(tabs, "m1", kind)
        size = rows.create_row(tabs, "m1", "chart", layer=name, field="size", project=project)
        tabs = model.with_row(tabs, "m1", size)
        listed = rows.create_row(tabs, "m1", "values", layer=name, field="kind", project=project)
        check(f"{name}: a list of values is made beside a chart of its field", listed["kind"] == "values")
        tabs = model.with_row(tabs, "m1", listed)
        bars = agent_widgets.chart_bars(dict(size, layer_id=layer.id()))  # the classes the histogram shows
        named = ["a", "b", "c", None, "O'Brien"]
        state = {"panel": tabs[0]}

        def filtered(picks, chosen=None):
            panel = dict(state["panel"], rows=rows.with_picks(state["panel"]["rows"], picks, project))
            panel["rows"][2] = dict(panel["rows"][2], chosen=list(listed["values"] if chosen is None else chosen))
            result = apply_pass(panel, project)
            panel["applied"] = result.applied
            state["panel"] = panel
            kept = sorted((agent_widgets._plain(feature["kind"]) for feature in layer.getFeatures()),
                          key=lambda value: (value is None, str(value)))
            return panel, result, kept

        def choice(values=(), others=False, frozen=named):
            return dict(values=list(values), others=others, named=list(frozen))

        panel, result, kept = filtered({kind["id"]: choice(["a", "O'Brien"])})
        check(f"{name}: Filtrer keeps the categories chosen in a chart", not result.error
              and kept == ["O'Brien", "a", "a", "a"], (layer.subsetString(), kept))
        check(f"{name}: the choice applied filters the layer", agent_widgets.filters_now(panel["rows"][0]))
        check(f"{name}: a project read keeps the choice its applied conditions hold",
              rows.applied_picks_only([panel], project)[0]["rows"][0].get("applied_pick") is not None)
        check(f"{name}: and takes out one they do not hold",
              "applied_pick" not in rows.applied_picks_only([dict(panel, applied={})], project)[0]["rows"][0])
        panel, result, kept = filtered({kind["id"]: choice([None], frozen=["a", "b", None])})
        check(f"{name}: NULL alone", not result.error and kept == [None], (layer.subsetString(), kept))
        panel, result, kept = filtered({kind["id"]: choice(["c", None])})
        check(f"{name}: NULL and a value", not result.error and kept == ["c", None], (layer.subsetString(), kept))
        panel, result, kept = filtered({kind["id"]: choice(others=True, frozen=["a", "b"])})
        check(f"{name}: the others are what the named bars were not, NULL with them", not result.error
              and kept == ["O'Brien", "c", None], (layer.subsetString(), kept))
        last = dict(low=bars[-1]["low"], high=bars[-1]["high"], last=True)
        panel, result, kept = filtered({size["id"]: last})
        check(f"{name}: the last class of a histogram keeps its high bound", not result.error
              and layer.featureCount() == bars[-1]["count"] == 1, (layer.subsetString(), bars[-1]))
        panel, result, kept = filtered({kind["id"]: choice(["a", "b"]), size["id"]: dict(low=0.0, high=3.5, last=False)})
        check(f"{name}: two charts of a layer cross their choices", not result.error
              and kept == ["a", "a", "a", "b"], (layer.subsetString(), kept))
        panel, result, kept = filtered({kind["id"]: choice(["b", "c"])}, chosen=["a", "b"])
        check(f"{name}: a chart and a list of values of one field add their conditions", not result.error
              and kept == ["b", "b"], (layer.subsetString(), kept))
        filtered_subset = layer.subsetString()
        undone = runner.undo("m1", project)
        check(f"{name}: Undo gives the layer the filter of the pass before", not undone.error
              and layer.subsetString() != filtered_subset and layer.featureCount() == 4, layer.subsetString())
        redone = runner.redo("m1", project)
        check(f"{name}: Redo writes the choice again", not redone.error and layer.subsetString() == filtered_subset)
        released = runner.unfilter(panel, project)
        check(f"{name}: Unfilter takes the choice back", not released.error and layer.subsetString() == ""
              and layer.featureCount() == 8, layer.subsetString())
        gone = dict(kind, field="gone")
        check(f"{name}: a choice whose field is gone stays a selection, left out by Filtrer",
              rows.with_picks([gone], {kind["id"]: choice(["a"])}, project) == [gone]
              and rows.left_out_pick([gone], {kind["id"]: choice(["a"])}, project)
              == "The chart field is no longer available.")
        runner.forget("m1")
    project.removeMapLayers([memory.id(), stored.id()])


def test_chart_choices_left_out(project):
    """A choice no condition can say stays a selection (rows.pick_field_refusal): a field of an expression, a joined
    field, a date and time or a time in categories, a layer gone; a date is taken. On real layers: memory, GeoPackage."""
    from qgis.core import QgsFeature, QgsField, QgsVectorFileWriter, QgsVectorLayerJoinInfo
    from qgis.PyQt.QtCore import QDate, QDateTime, QTime, QVariant
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import rows
    from filter_mate.core.modules import model

    memory = QgsVectorLayer("None?field=k:string&field=d:date&field=dt:datetime&field=tm:time&field=n:integer",
                            "Clocks", "memory")
    features = []
    for n in range(4):
        feature = QgsFeature(memory.fields())
        feature.setAttributes([f"k{n % 2}", QDate(2020, 1, 1 + n % 2), QDateTime(QDate(2022, 1, 1), QTime(12, 30, n)),
                               QTime(8, 0, n), n])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "clocks"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, str(WORK / "clocks.gpkg"), project.transformContext(), options)
    stored = QgsVectorLayer(f"{WORK / 'clocks.gpkg'}|layername=clocks", "Clocks stored", "ogr")
    lookup = QgsVectorLayer("None?field=k:string&field=label:string", "Lookup", "memory")
    for key, label in (("k0", "even"), ("k1", "odd")):
        feature = QgsFeature(lookup.fields())
        feature.setAttributes([key, label])
        lookup.dataProvider().addFeatures([feature])
    project.addMapLayers([memory, stored, lookup])
    for layer in (memory, stored):
        name = layer.name()
        layer.addExpressionField('"n" * 10', QgsField("tens", QVariant.Int))
        join = QgsVectorLayerJoinInfo()
        join.setJoinLayer(lookup)
        join.setJoinFieldName("k")
        join.setTargetFieldName("k")
        join.setPrefix("j_")
        join.setUsingMemoryCache(True)
        layer.addJoin(join)
        tabs = [model.make_module([], "Clocks")]

        def chart(field, **options):
            made = rows.create_row(tabs, "m1", "chart", layer=name, field=field, project=project, **options)
            return dict(made, layer_id=layer.id())

        invalid = "This chart choice cannot be saved as a filter."
        time = layer.fields().field("tm").type()
        expected = {"tens": invalid, "j_label": invalid, "dt": invalid, "d": "", "k": "",
                    # a GeoPackage keeps a time as a text, which a condition finds again
                    "tm": invalid if int(getattr(time, "value", time)) == 15 else ""}
        for field, said in expected.items():
            row = chart(field, shape="bars")
            check(f"{name}: why Filtrer leaves out a choice of {field}", rows.pick_field_refusal(row, project) == said,
                  rows.pick_field_refusal(row, project))
        dated = chart("d", shape="bars")
        bar = agent_widgets.chart_bars(dated)[0]
        picked = rows.with_picks([dated], {dated["id"]: dict(values=[bar["value"]], others=False, named=[])}, project)
        panel = dict(tabs[0], rows=picked)
        result = apply_pass(panel, project)
        check(f"{name}: a date chosen in a chart keeps its features", not result.error
              and layer.featureCount() == bar["count"], (layer.subsetString(), bar))
        layer.setSubsetString("")
        clocks = chart("dt", shape="bars")
        bar = agent_widgets.chart_bars(clocks)[0]
        choice = {clocks["id"]: dict(values=[bar["value"]], others=False, named=[])}
        check(f"{name}: a date and time chosen stays a selection", rows.with_picks([clocks], choice, project) == [clocks])
    gone = dict(rows.create_row([model.make_module([], "Gone")], "m1", "chart", layer=memory.name(), field="k",
                                project=project), layer_id=memory.id())
    project.removeMapLayers([memory.id(), stored.id(), lookup.id()])
    check("a choice of a chart whose layer is gone stays its own, left out by Filtrer",
          rows.with_picks([gone], {gone["id"]: dict(values=["k0"], others=False, named=[])}, project) == [gone]
          and rows.pick_field_refusal(gone, project) == "The chart field is no longer available.")


def test_chart_choice_follows_the_steps(project):
    """The choice a chart applied travels with its pass (the report's charts), Undo and Redo give back the one of the
    step they go to, Unfilter takes it back; ``filters_now`` reads the real filter of the layer (a negative check);
    a chart is found by the name of its layer, as the other rows."""
    from qgis.core import QgsFeature
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import rows, runner
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.modules import model

    layer = QgsVectorLayer("None?field=id:integer&field=kind:string", "Steps", "memory")
    features = []
    for n, kind in enumerate(["a", "a", "b", "c"]):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([n, kind])
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    project.addMapLayer(layer)
    runner.forget("m1")
    tabs = [model.make_module([], "Steps")]
    chart = rows.create_row(tabs, "m1", "chart", layer=layer.name(), field="kind", project=project)
    state = {"panel": model.with_row(tabs, "m1", chart)[0]}

    def filtered(values):
        before = state["panel"]
        pick = dict(values=list(values), others=False, named=["a", "b", "c"])
        panel = dict(before, rows=rows.with_picks(before["rows"], {chart["id"]: pick}, project))
        reports = []
        PanelPass(panel, project=project, launch=lambda *_args: False, environment=dict, on_done=reports.append,
                  rows_before=before["rows"]).start()
        state["panel"] = model.with_applied_picks(dict(before, applied=reports[0].applied), reports[0].charts)
        return reports[0]

    def picked(charts):
        return [(item.get("applied_pick") or {}).get("values") for item in charts]

    first = filtered(["a"])
    row = state["panel"]["rows"][0]
    check("a chart: its pass reports the choice it applied", not first.error and picked(first.charts) == [["a"]]
          and row["applied_pick"]["values"] == ["a"] and layer.featureCount() == 2, (layer.subsetString(), first.charts))
    check("a chart: filters_now reads that the layer holds its choice", agent_widgets.filters_now(row))
    held = layer.subsetString()
    layer.setSubsetString('"id" < 3')  # another filter in its place: the choice no longer filters the layer
    check("a chart: filters_now says no once the filter of the layer is another (negative)",
          not agent_widgets.filters_now(row), layer.subsetString())
    layer.setSubsetString(held)
    filtered(["b"])
    project.writeEntry("FilterMate", "modules", model.dumps([state["panel"]]))
    undone = runner.undo("m1", project)
    check("a chart: Undo gives back the choice of the pass before", not undone.error
          and picked(undone.charts) == [["a"]] and layer.featureCount() == 2, (undone.charts, layer.subsetString()))
    undone = runner.undo("m1", project)
    check("a chart: Undo of the first pass gives back no choice", not undone.error
          and picked(undone.charts) == [None] and layer.subsetString() == "", (undone.charts, layer.subsetString()))
    redone = runner.redo("m1", project)
    check("a chart: Redo gives its choice back", picked(redone.charts) == [["a"]] and layer.featureCount() == 2)
    released = runner.unfilter(dict(state["panel"], applied=redone.applied,
                                    rows=model.with_applied_picks(state["panel"], redone.charts)["rows"]), project)
    check("a chart: Unfilter takes the choice back", not released.error and picked(released.charts) == [None]
          and layer.subsetString() == "", (released.charts, layer.subsetString()))
    runner.forget("m1")
    moved = dict(model.make_module([], "Moved"), rows=[dict(chart, layer_id="an id of another session",
                                                            applied_pick=dict(values=["c"], named=[], others=False))])
    result = apply_pass(moved, project)
    check("a chart is found by the name of its layer, as the other rows",
          not result.error and layer.featureCount() == 1 and set(result.applied) == {layer.id()},
          (result.error, layer.subsetString()))
    runner.forget("m1")
    project.removeMapLayer(layer.id())


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    print("QGIS " + Qgis.QGIS_VERSION, flush=True)
    try:
        main()
    except Exception:
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
