#!/usr/bin/env python3
"""Undo and Redo of FILTERING in a real QGIS: a layer filtered since a step is left as it is (audit of 8 December, L2).

FILTERING filters a GeoPackage layer and a memory layer from it; then a custom panel adds its condition to one of
them; Undo with every layer: the other layers are restored, the one filtered since keeps its filter and its step, and
the user is told which layer was left. The panel takes its condition back: that step is undone in its turn. Redo of
a layer filtered since is left the same way. The texts are those the providers give back (subsetString), so a
provider that rewrote the text of a filter it took would show here as a layer wrongly said changed.

    docker run --rm --init --network none -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_filtering_undo.py
"""
import os
import sys
import tempfile
from pathlib import Path

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

APP = QgsApplication([], True)
APP.initQgis()

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("FM_REPO") or HERE.parents[1])
sys.path.insert(0, str(HERE))
packages = Path(tempfile.mkdtemp(prefix="fm-undo-"))
(packages / "filter_mate").symlink_to(ROOT, target_is_directory=True)
sys.path.insert(0, str(packages))

import make_fixtures  # noqa: E402

FAILURES = []
SOURCE = "\"name\" LIKE 'east%'"
TARGET = '"id" < 3'
PANEL = ' AND ("id" <> 1)'


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" -- {detail}" if not condition and detail else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def main():
    from filter_mate.adapters.undo_redo_handler import UndoRedoHandler
    from filter_mate.core.services.history_service import HistoryService

    project = QgsProject.instance()
    fixtures = make_fixtures.make_all(tempfile.mkdtemp())
    zones = QgsVectorLayer(fixtures["zones"] + "|layername=zones", "zones", "ogr")
    points = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer", "points", "memory")
    points.dataProvider().addFeatures([_point(points, n) for n in range(6)])
    project.addMapLayers([zones, points])
    check("the layers load", zones.isValid() and points.isValid() and zones.featureCount() > 0)

    history = HistoryService()
    layers = {zones.id(): {"infos": {}}, points.id(): {"infos": {}}}
    told = []
    handler = UndoRedoHandler(history, lambda: layers, lambda: project, lambda: None, lambda *args: None,
                              lambda title, message: told.append(message))

    def filtered(source_subset, target_subset):
        """FILTERING writes its filters, then records the step with the texts the layers give back."""
        before = {zones.id(): zones.subsetString(), points.id(): points.subsetString()}
        zones.setSubsetString(source_subset)
        points.setSubsetString(target_subset)
        history.push_global_state(zones.id(), zones.subsetString(), zones.featureCount(),
                                  {points.id(): (points.subsetString(), points.featureCount())},
                                  previous_expressions=before)

    all_zones, all_points = len(list(zones.getFeatures())), points.featureCount()
    filtered(SOURCE, TARGET)
    check("FILTERING filtered both layers", zones.subsetString() == SOURCE and points.subsetString() == TARGET)

    # A step that nobody changed since: Undo, Redo, Undo again take it whole, without a word.
    check("an Undo of a step nobody changed restores both layers",
          handler.handle_undo(zones, [points.id()], True) and zones.subsetString() == "" and points.subsetString() == ""
          and told == [], f"zones={zones.subsetString()!r} points={points.subsetString()!r} told={told}")
    check("and its Redo filters them again",
          handler.handle_redo(zones, [points.id()], True) and zones.subsetString() == SOURCE
          and points.subsetString() == TARGET and told == [], f"told={told}")

    # A panel adds its condition to the target since the step.
    points.setSubsetString(points.subsetString() + PANEL)
    added = points.subsetString()
    done = handler.handle_undo(zones, [points.id()], True)
    check("an Undo with a layer filtered since is not taken whole", done is False)
    check("the layer filtered since keeps its filter", points.subsetString() == added, points.subsetString())
    check("the other layer of the step is restored", zones.subsetString() == "", zones.subsetString())
    check("the user is told which layer was left",
          len(told) == 1 and "points" in told[0] and "zones" not in told[0], f"{told}")
    check("the layer left keeps its step to undo", history.can_undo and points.id() in history.peek_undo().layer_ids
          and zones.id() not in history.peek_undo().layer_ids)

    # The panel takes its condition back: the step of the target is its own again.
    points.setSubsetString(TARGET)
    told.clear()
    check("once the panel took its condition back, the step left is undone",
          handler.handle_undo(points, [], False) and points.subsetString() == "" and told == [],
          f"points={points.subsetString()!r} told={told}")

    # Redo of a layer filtered since the Undo: left the same way (the last step undone is the part of points).
    points.setSubsetString('"id" = 5')  # the user, in the layer properties
    told.clear()
    check("a Redo of a layer filtered since the Undo leaves it",
          not handler.handle_redo(points, [], False) and points.subsetString() == '"id" = 5'
          and len(told) == 1 and "points" in told[0] and history.can_redo,
          f"points={points.subsetString()!r} told={told}")
    points.setSubsetString("")
    told.clear()
    check("back as the Undo left it, the Redo is taken",
          handler.handle_redo(points, [], False) and points.subsetString() == TARGET
          and told == [], f"points={points.subsetString()!r} told={told}")
    # Review of 2026-12-08: Unfilter empties the layers without a step; with no filter, nothing is lost: Undo
    # restores them. Then a layer left: a second Undo on the same step goes ahead.
    history.clear()
    zones.setSubsetString("")
    points.setSubsetString("")
    filtered(SOURCE, TARGET)
    filtered(SOURCE + " AND \"id\" > 0", '"id" < 2')
    zones.setSubsetString("")  # Unfilter
    points.setSubsetString("")
    told.clear()
    check("an Undo after an Unfilter gives the layers the filter of the step before",
          handler.handle_undo(zones, [points.id()], True) and zones.subsetString() == SOURCE
          and points.subsetString() == TARGET and told == [], f"zones={zones.subsetString()!r} told={told}")
    points.setSubsetString(TARGET + PANEL)
    check("a layer filtered since is left, and the user told a second Undo goes ahead",
          not handler.handle_undo(zones, [points.id()], True) and points.subsetString() == TARGET + PANEL
          and zones.subsetString() == "" and len(told) == 1 and "again" in told[0], f"told={told}")
    check("the second Undo restores it anyway",
          handler.handle_undo(zones, [points.id()], True) and points.subsetString() == "" and len(told) == 1
          and not history.can_undo, f"points={points.subsetString()!r} told={told}")

    # H3 and H4: the chain of a run as the dock drives it, the layers read before, the step recorded after. The
    # reading pushed empty steps (one Undo in two did nothing), and a run refused after it emptied Redo.
    history.clear()
    zones.setSubsetString("")
    points.setSubsetString("")
    told.clear()

    def parameters():
        targets = [{"layer_id": points.id(), "layer_provider_type": "memory"}]
        return {"infos": {"layer_provider_type": "ogr"}, "task": {"layers": targets}}

    def run(source_subset, target_subset):
        params = parameters()
        handler.initialize_filter_history(zones, params["task"]["layers"], params)
        zones.setSubsetString(source_subset)
        points.setSubsetString(target_subset)
        handler.push_filter_to_history(zones, params, zones.featureCount(), "ogr", 2)

    second = SOURCE + " AND \"id\" > 0"
    run(SOURCE, TARGET)
    run(second, '"id" < 2')
    check("two filters are two steps", len(history.get_undo_stack()) == 2,
          f"{[entry.description for entry in history.get_undo_stack()]}")
    check("an Undo gives the filters of the first back",
          handler.handle_undo(zones, [points.id()], True) and zones.subsetString() == SOURCE
          and points.subsetString() == TARGET, f"zones={zones.subsetString()!r}")
    refused = parameters()
    handler.initialize_filter_history(zones, refused["task"]["layers"], refused)  # then refused: nothing recorded
    check("a run read and never recorded keeps Redo", history.can_redo)
    check("and the Redo filters again", handler.handle_redo(zones, [points.id()], True) and zones.subsetString() == second)
    check("two Undo take every filter away",
          handler.handle_undo(zones, [points.id()], True) and handler.handle_undo(zones, [points.id()], True)
          and zones.subsetString() == "" and points.subsetString() == "" and not history.can_undo and told == [],
          f"zones={zones.subsetString()!r} told={told}")

    zones.setSubsetString("")
    points.setSubsetString("")
    check("the layers give all their features back",
          len(list(zones.getFeatures())) == all_zones and points.featureCount() == all_points)

    print(f"{'ALL PASSED' if not FAILURES else str(len(FAILURES)) + ' FAILED'}", flush=True)
    os._exit(1 if FAILURES else 0)


def _point(layer, number):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(number, 0)))
    feature.setAttributes([number])
    return feature


main()
