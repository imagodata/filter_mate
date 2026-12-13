"""Panels proposed from a project on real QGIS/Qt. Run with python3 in a qgis/qgis image.

    docker run --rm --init -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_project_profile.py

A small fibre project in memory: three levels of nested zones, connection points (in another CRS), cables,
buildings and a table. The profile reads it within its budget, proposes zones, a shared field and an exploration,
and leaves the project as it was: no selection, no filter, no entry, not modified.
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = Path(tempfile.mkdtemp(prefix="fm_project_profile_"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = str(WORK / "auth")
os.environ["FILTERMATE_LOG_DIR"] = str(WORK / "logs")
(WORK / "filter_mate").symlink_to(Path(__file__).resolve().parents[2], target_is_directory=True)
sys.path.insert(0, str(WORK))
sys.dont_write_bytecode = True

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,  # noqa: E402
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)

RESULTS = []
STATUSES = ("installed", "planned", "to redo")
TYPES = ("house", "flats", "shop", "school", "town hall")


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} project profile: {label}"
          + (f"  -- {str(detail)[:300]}" if not condition and detail != "" else ""), flush=True)


def layer(uri, name, rows):
    """A memory layer of ``rows``: (geometry, attributes)."""
    made = QgsVectorLayer(uri, name, "memory")
    features = []
    for geometry, attributes in rows:
        feature = QgsFeature(made.fields())
        if geometry is not None:
            feature.setGeometry(geometry)
        feature.setAttributes(list(attributes))
        features.append(feature)
    made.dataProvider().addFeatures(features)
    made.updateExtents()
    return made


def square(x, y, size):
    return QgsGeometry.fromRect(QgsRectangle(x, y, x + size, y + size))


def zones(name, count_x, size):
    """Polygons tiling 0..3000 x 0..1000, ``size`` wide; the NRO of each is the column of 1000 m it lies in."""
    rows, number = [], 0
    for column in range(count_x):
        for row in range(int(1000 // size)):
            number += 1
            x = column * size
            rows.append((square(x, row * size, size), (number, f"{name} {number:03d}", f"NRO-{int(x // 1000) + 1}")))
    return layer("Polygon?crs=EPSG:2154&field=id:integer&field=nom:string&field=code_nro:string", name, rows)


def fibre_project(project):
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:2154"))
    nro = zones("NRO", 3, 1000)  # 3
    sro = zones("SRO", 6, 500)  # 12
    zapbo = zones("ZAPBO", 12, 250)  # 48
    to_wgs84 = QgsCoordinateTransform(project.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), project)
    points = []
    for n in range(500):
        x, y = 5 + (n * 37) % 2990, 5 + (n * 53) % 990
        point = to_wgs84.transform(QgsPointXY(x, y))
        points.append((QgsGeometry.fromPointXY(point), (n + 1, f"NRO-{x // 1000 + 1}", STATUSES[n % 3], n % 24 + 1)))
    pbo = layer("Point?crs=EPSG:4326&field=id:integer&field=code_nro:string&field=statut:string"
                "&field=nb_prises:integer", "Connection points", points)
    cables = layer("LineString?crs=EPSG:2154&field=id:integer&field=code_nro:string&field=statut:string"
                   "&field=longueur:double", "Cables", [
                       (QgsGeometry.fromPolylineXY([QgsPointXY((n * 10) % 2990, (n * 7) % 990),
                                                    QgsPointXY((n * 10) % 2990 + 9, (n * 7) % 990 + 9)]),
                        (n + 1, f"NRO-{(n * 10) % 2990 // 1000 + 1}", STATUSES[n % 3], 12.7 + n * 1.5))
                       for n in range(300)])
    buildings = layer("Polygon?crs=EPSG:2154&field=id:integer&field=code_nro:string&field=type:string"
                      "&field=nb_logements:integer", "Buildings", [
                          (square((n * 3) % 2990, (n * 11) % 990, 4),
                           (n + 1, f"NRO-{(n * 3) % 2990 // 1000 + 1}", TYPES[n % 5], n % 60 + 1))
                          for n in range(1000)])
    table = layer("None?field=id:integer&field=code_nro:string&field=client:string", "Clients", [
        (None, (n + 1, f"NRO-{n % 3 + 1}", f"client {n}")) for n in range(40)])
    for made in (nro, sro, zapbo, pbo, cables, buildings, table):
        project.addMapLayer(made)
    return dict(nro=nro, sro=sro, zapbo=zapbo, pbo=pbo, cables=cables, buildings=buildings, table=table)


def untouched(project, layers, label):
    check(f"{label}: no selection, no filter", all(item.selectedFeatureCount() == 0 and item.subsetString() == ""
                                                   for item in layers.values()))
    check(f"{label}: the project is not modified", not project.isDirty())
    check(f"{label}: no entry written", project.readEntry("FilterMate", "modules", "")[0] == "")


def main():
    from filter_mate.adapters.modules import project_profile, rows, store
    from filter_mate.core.modules import model, profile

    project = QgsProject.instance()
    layers = fibre_project(project)
    project.setDirty(False)

    start = time.monotonic()
    described = project_profile.read_project(project)
    elapsed = time.monotonic() - start
    print(f"read_project: {elapsed * 1000:.0f} ms for {len(described.layers)} layers", flush=True)
    check("read within its budget", elapsed < project_profile.BUDGET + 0.5, elapsed)
    by_id = {item.layer_id: item for item in described.layers}
    check("every vector layer is described", set(by_id) == {item.id() for item in layers.values()})
    nro, pbo, table = by_id[layers["nro"].id()], by_id[layers["pbo"].id()], by_id[layers["table"].id()]
    check("a zone layer: polygon, count, key and almost unique label",
          nro.geometry == profile.POLYGON and nro.feature_count == 3 and nro.key == "id"
          and next(f for f in nro.fields if f.name == "nom").distinct == 3, nro)
    check("the key field is technical, a zone code is not",
          next(f for f in nro.fields if f.name == "id").technical
          and not next(f for f in pbo.fields if f.name == "code_nro").technical)
    check("an extent in another CRS is placed in the project's",
          pbo.extent is not None and profile._inside(pbo.extent, nro.extent) >= profile.COVER, pbo.extent)
    check("a table has no geometry and no extent", table.geometry == profile.NONE and table.extent is None)
    statut = next(f for f in pbo.fields if f.name == "statut")
    check("few values are read with their list", statut.distinct == 3 and set(statut.values) == set(STATUSES), statut)
    prises = next(f for f in pbo.fields if f.name == "nb_prises")
    check("a number is read with its bounds", prises.kind == profile.INTEGER and (prises.minimum, prises.maximum)
          == (1.0, 24.0), prises)
    untouched(project, layers, "after reading")

    found = project_profile.propose_panels(project)
    for proposal in found.proposals:
        print(f"  {proposal.kind}: {proposal.title!r} — {proposal.reason}", flush=True)
        for row in proposal.rows:
            targets = [t["layer_name"] for t in row["options"].get("targets", ())]
            print(f"    {row['kind']} {row['layer_name']}.{row['field'] or '-'}" + (f" -> {targets}" if targets else ""),
                  flush=True)
    kinds_found = [proposal.kind for proposal in found.proposals]
    check("zones, a shared field and an exploration", kinds_found == [profile.ZONES, profile.SHARED_FIELD,
                                                                      profile.EXPLORE], kinds_found)
    zones_panel, shared, explore = found.proposals
    check("the zones from the widest", [row["layer_name"] for row in zones_panel.rows] == ["NRO", "SRO", "ZAPBO"]
          and zones_panel.reason == "NRO → SRO → ZAPBO → 3 network layers.", zones_panel.reason)
    check("the network, the most features first, the table left out",
          [t["layer_name"] for t in zones_panel.rows[-1]["options"]["targets"]]
          == ["Buildings", "Connection points", "Cables"])
    check("every layer filtered by its own code", shared.title == "By code_nro" and len(shared.rows) == 7)
    check("the buildings explored", explore.title == "Explore Buildings" and [
        (row["kind"], row["field"]) for row in explore.rows] == [("stat", ""), ("chart", "type"),
                                                               ("range", "nb_logements")])
    made = []
    for proposal in found.proposals:
        module = profile.to_module(proposal, made)
        check(f"{proposal.title}: the model keeps the panel as it is", model.with_module(made, module)[-1] == module)
        made = model.with_module(made, module)
    tabs = [model.make_module([], "Check")]
    asked = rows.create_row(tabs, "m1", "values", layer="Buildings", field="code_nro", project=project)
    ours = next(row for row in made[1]["rows"] if row["layer_name"] == "Buildings")
    check("a values row lists what the panel itself would", ours["values"] == asked["values"], ours["values"])
    asked = rows.create_row(tabs, "m1", "cross", layer="NRO", targets=["SRO"], project=project)
    check("a zone lists its features by the key the panel finds", made[0]["rows"][0]["key"] == asked["key"] == "id")
    check("the same project gives the same panels", project_profile.propose_panels(project) == found)
    untouched(project, layers, "after proposing")

    start = time.monotonic()
    late = project_profile.read_project(project, budget=0)
    check("no time: values unknown, no error", all(f.distinct is None for item in late.layers for f in item.fields)
          and time.monotonic() - start < 1.0)
    check("no time: nothing to propose, and a reason", not profile.propose(late).proposals
          and profile.propose(late).reason)
    project_profile.MAX_STAT_FEATURES = 999  # the buildings (1000) are too many to read on the main thread
    try:
        bounded = project_profile.read_project(project)
    finally:
        from filter_mate.adapters.public_api.introspection import MAX_STAT_FEATURES
        project_profile.MAX_STAT_FEATURES = MAX_STAT_FEATURES
    big = next(item for item in bounded.layers if item.name == "Buildings")
    check("a layer above the bound is not read", all(f.distinct is None for f in big.fields))
    check("then the next richest layer is explored",
          profile.propose(bounded).proposals[-1].title.startswith("Explore Connection"),
          [p.title for p in profile.propose(bounded).proposals])
    untouched(project, layers, "after bounded reads")

    # From here the project is changed on purpose: a panel of the project is not proposed again, a protected layer
    # is not filtered.
    store.write_modules(made[:1], project)
    again = project_profile.propose_panels(project)
    check("a panel already there is not proposed again",
          [p.kind for p in again.proposals] == [profile.SHARED_FIELD, profile.EXPLORE])
    from filter_mate.adapters.agent.protected_layers import write_ids
    write_ids([layers["buildings"].id()], project)
    guarded = project_profile.propose_panels(project)
    check("a protected layer is never filtered", all(row["layer_name"] != "Buildings" or row["kind"] in ("stat", "chart")
                                                     for p in guarded.proposals for row in p.rows))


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
