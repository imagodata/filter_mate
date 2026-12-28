# -*- coding: utf-8 -*-
"""« Undo » of the agent never stays stuck and loses nothing without saying it, in a real (headless) QGIS, no network.

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_agent_undo_never_stuck.py

2026-12-27 (audit, I3, I4 and two minor findings; the second part: the review of 2026-12-28). The WFS server is the one of check_stream_extent_clip.py (5000 points,
a row of 100 by 50, 10 m apart); what a layer shows is compared with a truth computed from the position of the points,
apart from QGIS. The turns go through ``TurnCheckpoint`` as the engine drives it: ``begin``, the tool, ``end_call``,
``commit``.

* ``local_copy`` of a layer cut to its work area, with that cut alone, with a filter of the user under it, or with no work
  area at all (the turn was not even recorded): Undo makes the layer read its service again, cut and filtered as it was,
  and the turns before it are reached; Redo reads the copy again;
* a copy put back on its service by the agent (action back), a copy made again, a file gone, a layer the user moved
  since: what can be given back is, the rest is named once, and the history goes on;
* a layer in editing mode holds the turn, as before, and says so; its edits are never touched;
* a layer the turn added, holding edits the user did not save, is not removed: the rest of the turn is undone;
* a layer the user loads while a tool runs is not the turn's; one a script of Processing adds is;
* the edits saved in the copy since, in the three ways QGIS saves them, never leave the map without a word;
* each thing left has the reason it was left for, and a turn that waits has moved nothing.

Prints one PASS / FAIL line per check; exits with 1 when one failed.
"""
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import check_stream_extent_clip as fixture  # noqa: E402  (the servers and the plugin link)
from check_stream_zone import box, clean, setup_catalog  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter,
    QgsVectorLayer,
)

RESULTS = fixture.RESULTS
check = fixture.check

ZONE = (-5, -5, 505, 305)  # 51 x 31 = 1581 points: over the copy threshold when the layer is added, so on its service
OTHER_ZONE = (695, 95, 805, 205)  # 11 x 11 = 121 points, none of them in the first area


def options():
    from filter_mate.config.config import ENV_VARS
    return ENV_VARS["CONFIG_DATA"]["APP"]["OPTIONS"]


def geopackage(name, count=5):
    """A file of points of this computer, its path."""
    layer = QgsVectorLayer("Point?crs=EPSG:3857&field=rank:integer", name, "memory")
    features = []
    for rank in range(count):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([rank])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(rank, rank)))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    path = os.path.join(tempfile.mkdtemp(), f"{name}.gpkg")
    saving = QgsVectorFileWriter.SaveVectorOptions()
    saving.driverName, saving.layerName = "GPKG", name
    QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), saving)
    return path


def local_layer(name):
    layer = QgsVectorLayer(f"{geopackage(name)}|layername={name}", name, "ogr")
    QgsProject.instance().addMapLayer(layer)
    return layer


class Turns:
    """The turns of the agent, as the engine makes them."""

    def __init__(self):
        from filter_mate.adapters.agent.turn_checkpoint import TurnCheckpoint
        from filter_mate.adapters.public_api.operations import _api_service
        self.point, self.count = TurnCheckpoint(), 0
        _api_service().history.clear()

    def run(self, *calls):
        """One turn: ``(tool, its arguments, what it does)`` each; the names it is recorded under."""
        from filter_mate.core.agent.messages import ToolCallPart
        for tool, arguments, change in calls:
            self.count += 1
            call = ToolCallPart(f"call-{self.count}", tool, arguments)
            self.point.begin(call)
            change()
            self.point.end_call(call, SimpleNamespace(is_error=False, content=""))
        return list(self.point.commit())


def why(left):
    """The reason each thing left was left for, by its name."""
    return {str(name): getattr(name, "why", "") for name in left}


def words(left, undo=True):
    from filter_mate.ui.controllers.agent_card_texts import left_as_is
    return left_as_is(left, undo).strip()


def copy_call(layer, **arguments):
    from filter_mate.adapters.public_api import stream_copy as copy_tool
    return ("local_copy", {"layer": layer.id(), **arguments}, lambda: copy_tool.local_copy(layer.id(), **arguments))


def filter_call(layer, subset):
    return ("apply_filter", {"layer": layer.id()}, lambda: layer.setSubsetString(subset))


def on_service(control, name, zone=ZONE):
    """A WFS layer on its service, cut to ``zone``; the threshold of the copies is then over what it holds."""
    options()["STREAM_COPY"]["auto_features"] = {"value": 1000}
    answer = control.add_service_layer("ign_wfs", "fm:keyed", name=name, area=f"SRID=3857;{box(*zone)}")
    options()["STREAM_COPY"]["auto_features"] = {"value": 5000}
    return QgsProject.instance().mapLayer(answer["layer_id"])


def state(layer):
    return layer.providerType(), layer.subsetString()[:90], sum(1 for _feature in layer.getFeatures())


# --- I3: the local copy ------------------------------------------------------------------------------------------------

def check_copy_of_a_zone(control, port):
    """The layer cut to its work area alone (I3): Undo stayed refused, and held every turn before it."""
    from filter_mate.adapters.qgis import work_area_cut
    clean(QgsProject.instance())
    communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
    zone, area = layer.subsetString(), fixture.inside(*ZONE)
    turns.run(filter_call(communes, '"rank" < 2'))
    turns.run(copy_call(layer))
    held = layer.providerType() == "ogr" and layer.subsetString() == "" and fixture.shown(layer) == area
    check("zone: the turn made the copy of the area", held and zone.startswith("intersects_bbox("), state(layer))
    path = layer.source().split("|")[0]
    restored, left = turns.point.undo()
    check("zone: undone, the layer reads its service again, cut to its area",
          restored == ["Parcelles"] and not left and layer.providerType() == "WFS" and layer.subsetString() == zone
          and fixture.shown(layer) == area, (restored, left, state(layer)))
    check("zone: and its work area is the one it had", work_area_cut.kept_cut(layer) == zone, work_area_cut.kept_cut(layer)[:90])
    restored, left = turns.point.undo()
    check("zone: the turn before it is reached at the next click", restored == ["communes"] and not left
          and communes.subsetString() == "" and not turns.point.can_undo(), (restored, left, communes.subsetString()))
    turns.point.redo()
    restored, left = turns.point.redo()
    check("zone: done again, the layer reads the same copy", restored == ["Parcelles"] and not left
          and layer.providerType() == "ogr" and layer.source().split("|")[0] == path and fixture.shown(layer) == area
          and communes.subsetString() == '"rank" < 2', (restored, left, state(layer)))
    restored, left = turns.point.undo()
    check("zone: and undone once more", layer.providerType() == "WFS" and layer.subsetString() == zone and not left,
          (restored, left, state(layer)))


def check_copy_under_a_filter(control, port):
    """Another filter beside the cut."""
    clean(QgsProject.instance())
    communes, layer, turns = local_layer("communes"), on_service(control, "Filtrées"), Turns()
    zone = layer.subsetString()
    both = f'("num" < 300) AND {zone}'
    layer.setSubsetString(both)
    under = [n for n in fixture.inside(*ZONE) if n < 300]
    taken = layer.subsetString() == both and fixture.shown(layer) == under
    turns.run(filter_call(communes, '"rank" < 2'))
    turns.run(copy_call(layer))
    check("zone and filter: the copy keeps the filter, without the cut", taken and layer.providerType() == "ogr"
          and layer.subsetString() == '"num" < 300' and fixture.shown(layer) == under, state(layer))
    restored, left = turns.point.undo()
    check("zone and filter: undone, both are on the service, as they were written", restored == ["Filtrées"] and not left
          and layer.providerType() == "WFS" and layer.subsetString() == both and fixture.shown(layer) == under,
          (restored, left, state(layer)))
    turns.point.undo()
    check("zone and filter: the turn before it is reached", communes.subsetString() == "", communes.subsetString())
    clean(QgsProject.instance())
    # The copy, then a filter on it, then a style, in one turn: the whole of it goes back.
    from filter_mate.adapters.public_api import layer_style
    layer, turns = on_service(control, "Tout"), Turns()
    zone = layer.subsetString()
    before = layer.renderer().symbol().color().name()
    turns.run(copy_call(layer), filter_call(layer, '"num" < 40'),
              ("set_layer_style", {"layer": layer.id()}, lambda: layer_style.set_layer_style(layer.id(), "single",
                                                                                             color="#123456")))
    made = layer.providerType() == "ogr" and layer.subsetString() == '"num" < 40' \
        and layer.renderer().symbol().color().name() == "#123456"
    restored, left = turns.point.undo()
    check("copy, filter and style in one turn: all of it undone", made and not left and layer.providerType() == "WFS"
          and layer.subsetString() == zone and layer.renderer().symbol().color().name() == before,
          (made, restored, left, state(layer), layer.renderer().symbol().color().name(), before))
    restored, left = turns.point.redo()
    check("copy, filter and style in one turn: all of it done again", not left and layer.providerType() == "ogr"
          and layer.subsetString() == '"num" < 40' and layer.renderer().symbol().color().name() == "#123456",
          (restored, left, state(layer)))
    # Back to before its second step only: the copy stays.
    restored, left = turns.point.undo_to_step(1)
    check("back to before the filter: the copy is still read, whole", not left and layer.providerType() == "ogr"
          and layer.subsetString() == "" and layer.renderer().symbol().color().name() == before,
          (restored, left, state(layer)))
    turns.point.undo()
    restored, left = turns.point.undo_to_step(0)
    check("back to before the copy: the service, cut to its area", not left and layer.providerType() == "WFS"
          and layer.subsetString() == zone, (restored, left, state(layer)))
    restored, left = turns.point.undo()
    check("and that one undone: the copy, its filter and its style", not left and layer.providerType() == "ogr"
          and layer.subsetString() == '"num" < 40' and layer.renderer().symbol().color().name() == "#123456",
          (restored, left, state(layer)))


def check_copy_without_a_zone(control, port):
    """A layer of a service read whole, copied over an area: no filter moved, the turn was not recorded at all."""
    from filter_mate.adapters.qgis import work_area_cut
    clean(QgsProject.instance())
    layer, turns = fixture.wfs_layer(port, "keyed"), Turns()
    layer.setName("Entière")
    whole, there = fixture.shown(layer), fixture.inside(*OTHER_ZONE)
    names = turns.run(copy_call(layer, area=f"SRID=3857;{box(*OTHER_ZONE)}"))
    check("no zone: the turn that made the copy is recorded, under the name of the layer", names == ["Entière"]
          and turns.point.can_undo() and layer.providerType() == "ogr" and fixture.shown(layer) == there,
          (names, turns.point.can_undo(), state(layer)))
    restored, left = turns.point.undo()
    check("no zone: undone, the layer reads its whole service again, with no work area", restored == ["Entière"]
          and not left and layer.providerType() == "WFS" and layer.subsetString() == "" and fixture.shown(layer) == whole
          and work_area_cut.kept_cut(layer) == "", (restored, left, state(layer), work_area_cut.kept_cut(layer)[:60]))
    clean(QgsProject.instance())
    # A copy of another area than the one the layer was cut to: that one comes back, not the area of the copy.
    layer, turns = on_service(control, "Ailleurs"), Turns()
    zone = layer.subsetString()
    turns.run(copy_call(layer, area=f"SRID=3857;{box(*OTHER_ZONE)}"))
    moved = layer.providerType() == "ogr" and fixture.shown(layer) == there
    restored, left = turns.point.undo()
    check("another area: undone, the layer is cut to the one it had", moved and not left and layer.providerType() == "WFS"
          and layer.subsetString() == zone and work_area_cut.kept_cut(layer) == zone
          and fixture.shown(layer) == fixture.inside(*ZONE), (moved, restored, left, state(layer)))


def check_back_and_again(control, port):
    """The two other actions of the tool, and what can no longer be given back."""
    from filter_mate.adapters.public_api import stream_copy as copy_tool
    clean(QgsProject.instance())
    communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
    zone, area = layer.subsetString(), fixture.inside(*ZONE)
    turns.run(filter_call(communes, '"rank" < 2'))
    copy_tool.local_copy(layer.id())
    layer.setSubsetString('"num" < 300')
    under = [n for n in area if n < 300]
    turns.run(copy_call(layer, action="back"))
    back = layer.providerType() == "WFS" and zone in layer.subsetString()
    restored, left = turns.point.undo()
    check("action back undone: the layer reads its copy again, never its whole service", back and not left
          and layer.providerType() == "ogr" and layer.subsetString() == '"num" < 300' and fixture.shown(layer) == under,
          (back, restored, left, state(layer)))
    turns.point.redo()
    check("action back done again: its service, cut to its area and filtered", layer.providerType() == "WFS"
          and zone in layer.subsetString() and '"num" < 300' in layer.subsetString() and fixture.shown(layer) == under,
          state(layer))
    # The file of the copy is gone: nothing to read again, the layer stays on its service, and it is said once.
    turns.point.undo()
    path = layer.source().split("|")[0]
    turns.point.redo()
    held = layer.subsetString()
    os.remove(path)
    restored, left = turns.point.undo()
    check("a copy whose file is gone: the layer stays as it is, cut to its area, and is named", why(left)
          == {"Parcelles": "gone"} and layer.providerType() == "WFS" and layer.subsetString() == held,
          (restored, why(left), state(layer)))
    restored, left = turns.point.undo()
    check("a copy whose file is gone: the turn before it is reached at the next click", communes.subsetString() == ""
          and restored == ["communes"], (restored, left, communes.subsetString()))
    clean(QgsProject.instance())
    # Copied again: the file of the first copy left with it, the new one stays and it is said.
    communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
    turns.run(filter_call(communes, '"rank" < 2'))
    copy_tool.local_copy(layer.id())
    turns.run(copy_call(layer, action="again"))
    path = layer.source().split("|")[0]
    restored, left = turns.point.undo()
    check("a copy made again: the one before it is gone, the layer keeps the new one and is named", why(left)
          == {"Parcelles": "replaced"} and layer.providerType() == "ogr" and layer.source().split("|")[0] == path,
          (restored, why(left), state(layer)))
    turns.point.undo()
    check("a copy made again: the turn before it is reached at the next click", communes.subsetString() == "",
          communes.subsetString())


def check_copy_the_user_moved(control, port):
    """What the user did to the layer since is theirs, and never holds the history."""
    from filter_mate.adapters.qgis import stream_copy
    clean(QgsProject.instance())
    communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
    zone = layer.subsetString()
    turns.run(filter_call(communes, '"rank" < 2'))
    turns.run(copy_call(layer))
    layer.setSubsetString('"num" < 12')  # the user filters the copy
    restored, left = turns.point.undo()
    check("the copy filtered by the user since: left as it is, named, and the history goes on", why(left)
          == {"Parcelles": "changed"}
          and layer.providerType() == "ogr" and layer.subsetString() == '"num" < 12' and turns.point.undo()[0] == ["communes"],
          (restored, left, state(layer)))
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    turns.run(copy_call(layer))
    stream_copy.switch_to_stream(layer)  # the user, from the dock: it is as the undo wants it, and the file is gone
    restored, left = turns.point.undo()
    check("the user back on the service since: nothing to say", not left and layer.providerType() == "WFS"
          and layer.subsetString() == zone and not turns.point.can_undo(), (restored, left, state(layer)))
    restored, left = turns.point.redo()
    check("and Redo of a copy whose file left with it: named, the layer stays cut to its area", why(left)
          == {"Parcelles": "gone"} and layer.providerType() == "WFS" and layer.subsetString() == zone,
          (restored, why(left), state(layer)))


def check_copy_in_editing_mode(control, port):
    """A layer being edited holds the turn, as a filter does: its edits are never touched, and it is said."""
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    zone = layer.subsetString()
    turns.run(copy_call(layer))
    layer.startEditing()
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(3, 3)))
    layer.addFeature(feature)
    restored, left = turns.point.undo()
    check("a copy being edited: the turn waits, the edits are there", restored == [] and left == ["Parcelles"]
          and turns.point.can_undo() and layer.isModified() and layer.providerType() == "ogr",
          (restored, left, turns.point.can_undo(), layer.isModified()))
    check("a copy being edited: it is said why", why(left) == {"Parcelles": "editing"} and words(left)
          == "Being edited: Parcelles. Save or discard the edits, then try again.", (why(left), words(left)))
    layer.rollBack()
    restored, left = turns.point.undo()
    check("a copy being edited: once out of the editing mode, undone", restored == ["Parcelles"] and not left
          and layer.providerType() == "WFS" and layer.subsetString() == zone, (restored, left, state(layer)))


def check_filter_refused():
    """A layer that does not take its filter back, though nobody edits it: named once, the history goes on."""
    clean(QgsProject.instance())
    first, second, turns = local_layer("communes"), local_layer("routes"), Turns()
    turns.run(filter_call(first, '"rank" < 2'))
    second.setSubsetString('"rank" > 1')
    turns.run(filter_call(second, '"rank" > 3'))
    real = second.setSubsetString
    second.setSubsetString = lambda text: False  # a database that no longer answers
    try:
        restored, left = turns.point.undo()
    finally:
        second.setSubsetString = real
    check("a filter refused: named, and the turn does not come back at each click", restored == [] and left == ["routes"]
          and second.subsetString() == '"rank" > 3', (restored, left, second.subsetString()))
    check("a filter refused: said so, not « changed since », and how to try again", words(left) == "Could not be put back, "
          "their source refused the filter: routes. Redo, then Undo tries again.", words(left))
    restored, left = turns.point.undo()
    check("a filter refused: the turn before it is reached", restored == ["communes"] and first.subsetString() == "",
          (restored, left, first.subsetString()))
    turns.point.redo()
    turns.point.redo()
    restored, left = turns.point.undo()
    check("a filter refused: Redo then Undo tries it again", restored == ["routes"] and not left
          and second.subsetString() == '"rank" > 1', (restored, left, second.subsetString()))


# --- I4 and the layers the user loads ------------------------------------------------------------------------------------

def add_call(control, path, name, meanwhile=None):
    def add():
        if meanwhile is not None:
            meanwhile()
        control.add_layer(path, name)
    return ("add_layer", {"source": path, "name": name}, add)


def named(name):
    found = QgsProject.instance().mapLayersByName(name)
    return found[0] if found else None


def check_unsaved_edits(control):
    """I4: the layer the turn added holds edits the user did not save."""
    clean(QgsProject.instance())
    communes, turns = local_layer("communes"), Turns()
    turns.run(filter_call(communes, '"rank" < 4'))
    turns.run(add_call(control, geopackage("ajoutee"), "Ajoutée"), add_call(control, geopackage("seconde"), "Seconde"),
              filter_call(communes, '"rank" < 2'))
    added = named("Ajoutée")
    added.startEditing()
    feature = QgsFeature(added.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(50, 50)))
    added.addFeature(feature)
    restored, left = turns.point.undo()
    still = named("Ajoutée")
    check("unsaved edits: the layer the turn added stays, with them", still is not None and still.isEditable()
          and still.isModified() and still.featureCount() == 6, (restored, left, still and still.featureCount()))
    check("unsaved edits: it is said, and which one", why(left) == {"Ajoutée": "unsaved"} and words(left)
          == "Not removed, they have unsaved edits: Ajoutée", (why(left), words(left)))
    check("unsaved edits: the rest of the turn is undone", named("Seconde") is None
          and communes.subsetString() == '"rank" < 4' and sorted(restored) == ["Seconde", "communes"],
          (restored, communes.subsetString()))
    restored, left = turns.point.undo()
    check("unsaved edits: the turn before it is reached", restored == ["communes"] and communes.subsetString() == ""
          and not left, (restored, left, communes.subsetString()))
    if still is None:
        return
    turns.point.redo()
    turns.point.redo()
    check("unsaved edits: done again, the layer is the one that stayed", named("Ajoutée") is still and still.isModified()
          and named("Seconde") is not None, (named("Ajoutée") is still, named("Seconde")))
    still.commitChanges()
    restored, left = turns.point.undo()
    check("unsaved edits: saved, the layer goes with its turn", named("Ajoutée") is None and not left, (restored, left))
    clean(QgsProject.instance())
    # The same when going back to a step.
    communes, turns = local_layer("communes"), Turns()
    turns.run(filter_call(communes, '"rank" < 2'), add_call(control, geopackage("ajoutee"), "Ajoutée"),
              filter_call(communes, '"rank" < 1'))
    added = named("Ajoutée")
    added.startEditing()
    added.deleteFeatures([1])
    restored, left = turns.point.undo_to_step(1)
    check("unsaved edits: going back to a step leaves that layer too, and says it", named("Ajoutée") is not None
          and why(left) == {"Ajoutée": "unsaved"} and communes.subsetString() == '"rank" < 2',
          (restored, why(left), communes.subsetString()))
    clean(QgsProject.instance())


def check_layers_of_the_user(control):
    """A layer the user loads while a tool of the agent runs (a download, a treatment: the events turn) is theirs."""
    from filter_mate.adapters.public_api import project_control
    project = QgsProject.instance()
    clean(project)
    turns = Turns()
    names = turns.run(add_call(control, geopackage("outil"), "De l'outil", meanwhile=lambda: local_layer("cadastre")))
    check("a layer loaded during a tool: the turn is recorded under its own layer only", names == ["De l'outil"], names)
    restored, left = turns.point.undo()
    check("a layer loaded during a tool: undone, the layer of the tool leaves, the user's stays", named("cadastre") is not None
          and named("De l'outil") is None and restored == ["De l'outil"], (restored, left, list(project.mapLayers())))
    clean(project)
    source, turns = local_layer("communes"), Turns()
    turns.run(("duplicate_layer", {"layer": source.id()}, lambda: project_control.duplicate_layer(source.id(), "Copie")))
    turns.point.undo()
    check("a layer duplicated by a tool still leaves with its turn", named("Copie") is None and named("communes") is source)
    clean(project)
    turns = Turns()
    turns.run(("run_pyqgis", {"code": ""}, lambda: local_layer("du code")))
    turns.point.undo()
    check("a layer added by the code of the agent still leaves with its turn", named("du code") is None)
    clean(project)


# --- the review of 2026-12-28 ----------------------------------------------------------------------------------------------

def check_filter_of_the_middle(control, port):
    """A filter set, the layer copied under it, the filter taken off: it was there neither before nor after the turn."""
    clean(QgsProject.instance())
    communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
    zone = layer.subsetString()
    turns.run(filter_call(communes, '"rank" < 2'))
    turns.run(filter_call(layer, f'("num" < 300) AND {zone}'), copy_call(layer), filter_call(layer, ""))
    made = state(layer)
    restored, left = turns.point.undo()
    check("a filter of the middle of the turn is never put back", made[0] == "ogr" and made[1] == "" and not left
          and layer.providerType() == "WFS" and layer.subsetString() == zone, (made, restored, why(left), state(layer)))
    restored, left = turns.point.redo()
    check("a filter of the middle of the turn: done again, the copy without it", not left and state(layer) == made,
          (restored, why(left), state(layer)))


def check_web_map_put_back(maps_port):
    """The copy of a web map goes with its way back, as before: read by its source alone it was no copy any more."""
    from filter_mate.adapters.public_api import stream_copy as copy_tool
    from filter_mate.adapters.qgis import stream_copy
    project = QgsProject.instance()
    clean(project)
    source = (f"type=xyz&url=http://127.0.0.1:{maps_port}/tiles/{{z}}/{{x}}/{{y}}.png&zmin=0&zmax=14&crs=EPSG:3857")
    tiles, turns = QgsRasterLayer(source, "Tuiles", "wms"), Turns()
    project.addMapLayer(tiles)
    copy_tool.local_copy(tiles.id(), extent_wkt="POLYGON((100000 100000, 300000 100000, 300000 250000, 100000 250000, "
                                                "100000 100000))", crs="EPSG:3857")
    path = tiles.source()
    copied = tiles.providerType() == "gdal" and stream_copy.is_local_copy(tiles)
    turns.run(copy_call(tiles, action="back"))
    back = tiles.providerType()
    restored, left = turns.point.undo()
    check("a web map put back on its service, undone: never on an image that is no longer known as a copy", copied
          and back == "wms" and (tiles.providerType() == "wms" or stream_copy.is_local_copy(tiles)) and tiles.isValid(),
          (copied, back, restored, why(left), tiles.providerType(), stream_copy.is_local_copy(tiles)))
    check("a web map put back on its service, undone: said, and the history goes on", why(left) == {"Tuiles": "gone"}
          and not os.path.exists(path) and not turns.point.can_undo(), (why(left), os.path.exists(path)))
    # And the copy itself, undone: its service again
    clean(project)
    tiles, turns = QgsRasterLayer(source, "Tuiles", "wms"), Turns()
    project.addMapLayer(tiles)
    turns.run(copy_call(tiles, extent_wkt="POLYGON((100000 100000, 300000 100000, 300000 250000, 100000 250000, "
                                          "100000 100000))", crs="EPSG:3857"))
    made = tiles.providerType()
    restored, left = turns.point.undo()
    print(f"  the copy of a web map undone: {made} -> {tiles.providerType()}, left {why(left)}, "
          f"known as a copy: {stream_copy.is_local_copy(tiles)}", flush=True)
    check("the copy of a web map undone: its service again", made == "gdal" and tiles.providerType() == "wms" and not left,
          (made, restored, why(left), tiles.providerType()))


def save_edits(layer, mode, change=True):
    """The user edits ``layer`` and saves, in the transaction mode ``mode`` of the project: ``(saved, what was heard)``.

    The mode is chosen now that the layer reads its copy: QGIS puts a layer in the groups of a mode as it comes to the
    project or as the mode is chosen, and a service that cannot be edited is in none."""
    project = QgsProject.instance()
    if mode != "Disabled":
        for chosen in ("Disabled", mode):
            project.setTransactionMode(getattr(Qgis.TransactionMode, chosen))
    heard, slots = [], {}
    for signal in ("beforeCommitChanges", "afterCommitChanges", "committedFeaturesAdded"):
        slots[signal] = lambda *_args, said=signal: heard.append(said)
        getattr(layer, signal).connect(slots[signal])
    opened = layer.startEditing() and layer.isEditable()
    buffer = type(layer.editBuffer()).__name__
    if change:
        feature = QgsFeature(layer.fields())
        feature.setAttribute("num", 7000)
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(3, 3)))
        opened = layer.addFeature(feature) and opened
    saved = layer.commitChanges()
    for signal, slot in slots.items():
        getattr(layer, signal).disconnect(slot)
    print(f"  {mode}, {'a change' if change else 'no change'}: {buffer}, opened {opened}, saved {saved}, "
          f"heard {heard}, errors {layer.commitErrors()}", flush=True)
    return bool(opened and saved and not layer.isEditable())


def check_edits_saved_in_the_copy(control, port):
    """Saved in the copy since, they would leave the map with it: the copy stays, and it is said. In each of the ways QGIS
    saves edits."""
    project = QgsProject.instance()
    modes = ["Disabled"] + (["AutomaticGroups", "BufferedGroups"] if hasattr(project, "setTransactionMode") else [])
    for mode in modes:
        clean(project)
        communes, layer, turns = local_layer("communes"), on_service(control, "Parcelles"), Turns()
        zone = layer.subsetString()
        turns.run(filter_call(communes, '"rank" < 2'))
        turns.run(copy_call(layer))
        opened = save_edits(layer, mode, change=False)
        restored, left = turns.point.undo()
        check(f"saved edits, {mode}: an editing mode left without a change is none", opened and restored == ["Parcelles"]
              and not left and layer.providerType() == "WFS", (opened, restored, why(left), state(layer)))
        turns.point.redo()
        saved = save_edits(layer, mode)
        restored, left = turns.point.undo()
        check(f"saved edits, {mode}: the copy that holds them stays on the map, and it is said", saved and restored == []
              and why(left) == {"Parcelles": "saved"} and layer.providerType() == "ogr" and 7000 in fixture.shown(layer)
              and words(left) == "Left as is, edits were saved in them since: Parcelles.",
              (saved, restored, why(left), words(left), state(layer)))
        restored, left = turns.point.undo()
        check(f"saved edits, {mode}: the turn before it is reached", restored == ["communes"] and not left,
              (restored, why(left)))
        # The user puts the layer back on its service, knowing it: nothing keeps them from it
        from filter_mate.adapters.qgis import stream_copy
        stream_copy.switch_to_stream(layer)
        check(f"saved edits, {mode}: the way back of the dock is as it was", layer.providerType() == "WFS"
              and layer.subsetString() == zone, state(layer))
        if mode != "Disabled":
            project.setTransactionMode(Qgis.TransactionMode.Disabled)
    clean(project)


def check_source_of_the_user(control, port):
    """Undone, the user makes the layer read another layer of the same server: Redo never takes it."""
    from qgis.core import QgsDataProvider
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    turns.run(copy_call(layer))
    turns.point.undo()
    chosen = layer.source().replace("fm:keyed", "fm:keyless")
    layer.setDataSource(chosen, layer.name(), "WFS", QgsDataProvider.ProviderOptions())
    held = layer.source()
    restored, left = turns.point.redo()
    check("another layer of the same server chosen since: Redo leaves it", "keyless" in held and why(left)
          == {"Parcelles": "changed"} and layer.source() == held, (restored, why(left), layer.providerType(), layer.source()))


def check_kept_file_and_refusal(control, port):
    """A copy kept with the project, whose service refuses the filter: it stays, and so does its file."""
    from filter_mate.adapters.agent import data_store
    from filter_mate.adapters.qgis import stream_copy
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    turns.run(copy_call(layer))
    path = layer.source().split("|")[0]
    layer.setCustomProperty(data_store.PERSISTENT_PROPERTY, True)  # what « Save the project and its data » writes
    real = layer.setSubsetString
    layer.setSubsetString = lambda text: not (layer.providerType() == "WFS" and text) and real(text)
    try:
        restored, left = turns.point.undo()
    finally:
        layer.setSubsetString = real
    check("a service that refuses the filter: the layer stays on its copy, never shown whole, and it is said",
          why(left) == {"Parcelles": "refused"} and layer.providerType() == "ogr"
          and fixture.shown(layer) == fixture.inside(*ZONE), (restored, why(left), state(layer)))
    stream_copy.switch_to_stream(layer)
    check("a service that refuses the filter: the file kept with the project survives the way back of the dock",
          os.path.isfile(path) and layer.providerType() == "WFS", (os.path.isfile(path), state(layer)))


def check_turn_that_waits(control, port):
    """A second layer is being edited: nothing moves, whichever way the turn goes back."""
    clean(QgsProject.instance())
    communes, routes, layer, turns = local_layer("communes"), local_layer("routes"), on_service(control, "Parcelles"), Turns()
    turns.run(filter_call(communes, '"rank" < 2'), copy_call(layer), filter_call(routes, '"rank" < 3'))
    before = [state(one) for one in (communes, layer, routes)]
    routes.startEditing()
    for name, go in (("Undo", turns.point.undo), ("back to a step", lambda: turns.point.undo_to_step(1))):
        restored, left = go()
        check(f"a turn that waits, {name}: nothing moved", restored == [] and why(left) == {"routes": "editing"}
              and [state(one) for one in (communes, layer, routes)] == before and turns.point.can_undo(),
              (restored, why(left), [state(one) for one in (communes, layer, routes)]))
    routes.rollBack()
    restored, left = turns.point.undo_to_step(1)
    check("a turn that waits: then it goes back to the step", not left and layer.providerType() == "WFS"
          and routes.subsetString() == "" and communes.subsetString() == '"rank" < 2', (restored, why(left), state(layer)))


def check_layer_kept_whole(control):
    """Kept for the edits not saved, the layer the turn added stays as its user has it: shown, selected, in its place."""
    from filter_mate.adapters.public_api import project_control
    project = QgsProject.instance()
    clean(project)
    turns, root = Turns(), project.layerTreeRoot()
    turns.run(add_call(control, geopackage("seconde"), "Seconde"),
              ("select_features", {"layer": "Seconde"}, lambda: project_control.select_features("Seconde", '"rank" > 2')),
              ("set_layers_visibility", {"layers": ["Seconde"]},
               lambda: root.findLayer(named("Seconde").id()).setItemVisibilityChecked(False)))
    second = named("Seconde")
    second.startEditing()
    second.deleteFeatures([1])
    held = (sorted(second.selectedFeatureIds()), root.findLayer(second.id()).itemVisibilityChecked())
    restored, left = turns.point.undo()
    check("a layer kept for its edits is left whole", named("Seconde") is second and why(left) == {"Seconde": "unsaved"}
          and (sorted(second.selectedFeatureIds()), root.findLayer(second.id()).itemVisibilityChecked()) == held
          and len(held[0]) > 0 and held[1] is False, (restored, why(left), held, sorted(second.selectedFeatureIds()),
                                                      root.findLayer(second.id()).itemVisibilityChecked()))
    second.rollBack()


def check_selection_and_style(control, port):
    """What a copy changes for the ids of a selection, and for a style QGIS writes back in other words."""
    from filter_mate.adapters.public_api import layer_style, project_control
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    layer.selectByIds([next(layer.getFeatures()).id()])
    turns.run(copy_call(layer), ("select_features", {"layer": "Parcelles"},
                                 lambda: project_control.select_features("Parcelles", '"num" < 3')))
    on_copy = sorted(layer.selectedFeatureIds())
    restored, left = turns.point.undo()
    check("features selected on the copy: undone, none of their ids is selected on the service", len(on_copy) == 3
          and layer.providerType() == "WFS" and layer.selectedFeatureCount() == 0 and not left,
          (on_copy, restored, why(left), layer.selectedFeatureIds()))
    turns.point.redo()
    check("features selected on the copy: done again, the same", sorted(layer.selectedFeatureIds()) == on_copy,
          (on_copy, layer.selectedFeatureIds()))
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    turns.run(copy_call(layer), ("set_layer_style", {"layer": layer.id()}, lambda: layer_style.set_layer_style(
        layer.id(), "graduated", field="num")))
    made = layer.renderer().type()
    for click in ("undone", "undone once more"):
        restored, left = turns.point.undo()
        check(f"copy and graduated style: {click}, its style of before", made == "graduatedSymbol" and not left
              and layer.renderer().type() == "singleSymbol" and layer.providerType() == "WFS",
              (made, restored, why(left), layer.renderer().type(), state(layer)))
        restored, left = turns.point.redo()
        check(f"copy and graduated style: {click}, then done again", not left and layer.providerType() == "ogr"
              and layer.renderer().type() == "graduatedSymbol", (restored, why(left), layer.renderer().type(), state(layer)))


def check_copied_then_removed(control, port):
    """Copied then removed in one turn: Undo brings the layer back on its service, as before the turn."""
    from filter_mate.adapters.public_api import project_control
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    zone = layer.subsetString()
    turns.run(copy_call(layer), ("remove_layers", {"layers": ["Parcelles"]},
                                 lambda: project_control.remove_layers(["Parcelles"])))
    for click in ("undone", "undone once more"):
        restored, left = turns.point.undo()
        found = named("Parcelles")
        check(f"copied then removed: {click}, the layer is back on its service, cut to its area", found is not None
              and not left and found.providerType() == "WFS" and found.subsetString() == zone,
              (restored, why(left), found and state(found)))
        turns.point.redo()
        check(f"copied then removed: {click}, then done again", named("Parcelles") is None)


def check_file_renamed_with_the_project(control, port):
    """« Save the project and its data » writes the copy under another name when its own is taken: its table keeps its."""
    import dataclasses
    import shutil
    from filter_mate.adapters.qgis import stream_copy
    clean(QgsProject.instance())
    layer, turns = on_service(control, "Parcelles"), Turns()
    turns.run(copy_call(layer))
    record = stream_copy.record_of(layer)
    renamed = os.path.join(tempfile.mkdtemp(), "autre_nom_2.gpkg")
    shutil.copy(record.path, renamed)
    turns.point.undo()
    try:
        stream_copy.switch_to_copy(layer, dataclasses.replace(record, path=renamed), subset="")
        failed = ""
    except RuntimeError as exc:
        failed = str(exc)
    check("a copy the project saved under another name is read again", not failed and layer.providerType() == "ogr"
          and fixture.shown(layer) == fixture.inside(*ZONE), (failed, state(layer)))


def check_layers_of_a_script():
    """A script of Processing adds a layer itself, in its task or as it ends: Undo takes it away with the turn."""
    from qgis.core import QgsProcessingAlgorithm, QgsProcessingContext, QgsProcessingFeedback, QgsProcessingProvider
    from filter_mate.adapters.public_api import processing_tools

    class Adds(QgsProcessingAlgorithm):
        def __init__(self, held=False):
            super().__init__()
            self.held = held

        def name(self):
            return "held" if self.held else "adds"

        displayName = name

        def createInstance(self):
            return Adds(self.held)

        def initAlgorithm(self, _config=None):
            pass

        def flags(self):
            found = super().flags()
            if self.held:
                scope = getattr(Qgis, "ProcessingAlgorithmFlag", None)
                found |= scope.NoThreading if scope is not None else QgsProcessingAlgorithm.Flag.FlagNoThreading
            return found

        def processAlgorithm(self, _values, _context, _feedback):
            return {}

        def postProcessAlgorithm(self, _context, _feedback):  # on the main thread
            local_layer("de la fin" if not self.held else "tenue")
            return {}

    class Scripts(QgsProcessingProvider):
        def id(self):
            return "another_plugin"

        def name(self):
            return "Another plugin"

        def loadAlgorithms(self):
            self.addAlgorithm(Adds())
            self.addAlgorithm(Adds(True))
    provider = Scripts()
    QgsApplication.processingRegistry().addProvider(provider)
    for name, layer_name in (("adds", "de la fin"), ("held", "tenue")):
        clean(QgsProject.instance())
        turns = Turns()
        algorithm = QgsApplication.processingRegistry().createAlgorithmById(f"another_plugin:{name}")

        def run():
            context = QgsProcessingContext()
            context.setProject(QgsProject.instance())
            processing_tools._run(algorithm, {}, context, QgsProcessingFeedback())
        names = turns.run(("run_algorithm", {"algorithm": f"another_plugin:{name}"}, run))
        came = named(layer_name) is not None
        restored, left = turns.point.undo()
        check(f"a layer an algorithm of another plugin adds itself ({name}) leaves with its turn", came
              and names == [layer_name] and named(layer_name) is None, (came, names, restored, why(left)))
    QgsApplication.processingRegistry().removeProvider(provider)


def main():
    print(f"QGIS {Qgis.QGIS_VERSION}", flush=True)
    from filter_mate.config.config import ENV_VARS
    from filter_mate.ui.controllers.stream_copy_actions import StreamCopyActions
    from filter_mate.adapters.qgis.coverage_layers import cache
    ENV_VARS.setdefault("CONFIG_DATA", {}).setdefault("APP", {}).setdefault("OPTIONS", {})["STREAM_COPY"] = {
        "max_pixels": {"value": 1000000}, "max_features": {"value": 200000}, "timeout_seconds": {"value": 60},
        "auto_features": {"value": 5000}, "chat_timeout_seconds": {"value": 120}}
    cache.set_cache_root(tempfile.mkdtemp())
    server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.WfsHandler)
    maps = ThreadingHTTPServer(("127.0.0.1", 0), fixture.MapHandler)
    for one in (server, maps):
        threading.Thread(target=one.serve_forever, daemon=True).start()
    QgsProject.instance().setFileName(os.path.join(tempfile.mkdtemp(), "etude.qgz"))
    actions = StreamCopyActions(None)
    actions.start()
    control = setup_catalog(server.server_port)
    for part, arguments in ((check_copy_of_a_zone, (control, server.server_port)),
                            (check_copy_under_a_filter, (control, server.server_port)),
                            (check_copy_without_a_zone, (control, server.server_port)),
                            (check_back_and_again, (control, server.server_port)),
                            (check_copy_the_user_moved, (control, server.server_port)),
                            (check_copy_in_editing_mode, (control, server.server_port)),
                            (check_filter_refused, ()), (check_unsaved_edits, (control,)),
                            (check_layers_of_the_user, (control,)),
                            (check_filter_of_the_middle, (control, server.server_port)),
                            (check_web_map_put_back, (maps.server_port,)),
                            (check_edits_saved_in_the_copy, (control, server.server_port)),
                            (check_source_of_the_user, (control, server.server_port)),
                            (check_kept_file_and_refusal, (control, server.server_port)),
                            (check_turn_that_waits, (control, server.server_port)),
                            (check_layer_kept_whole, (control,)),
                            (check_selection_and_style, (control, server.server_port)),
                            (check_copied_then_removed, (control, server.server_port)),
                            (check_file_renamed_with_the_project, (control, server.server_port)),
                            (check_layers_of_a_script, ())):
        try:
            part(*arguments)
        except Exception as exc:  # noqa: BLE001 - one part that fails must not hide the others
            import traceback
            traceback.print_exc()
            check(f"{part.__name__} went to its end", False, exc)
    check("the server refused no request", not fixture.REFUSED, fixture.REFUSED)
    actions.stop()


if __name__ == "__main__":
    import logging
    logging.raiseExceptions = False
    app = QgsApplication([], True)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    fixture._link(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        RESULTS.append(False)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed", flush=True)
    os._exit(1 if failed else 0)
