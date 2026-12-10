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
    check("folded picker is compact", not control.control.isVisible() and control.height() < 70, control.height())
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
    dock = types.SimpleNamespace(_fm_modules=types.SimpleNamespace(save=store.write_modules))
    tools = ModuleTools(dock, types.SimpleNamespace(name_of=lambda key: None))

    panel = tools.run("create_module", dict(title="Network", layout="groups"))["module"]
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
