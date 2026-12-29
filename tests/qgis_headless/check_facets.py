# -*- coding: utf-8 -*-
"""What the choices of two panels leave, on real layers (adapters/modules/facets.py, ui/controllers/panel_facets.py).

    docker run --rm --network none -v "$PWD:/src:ro" -e QT_QPA_PLATFORM=offscreen -e PYTHONDONTWRITEBYTECODE=1 \
      qgis/qgis:ltr python3 /src/tests/qgis_headless/check_facets.py

Districts, places and visits, linked as a project links them: kept in GeoPackages, shapefiles, SpatiaLite and memory.
The figures are compared with those counted here, before a filter is written, after it, and on a project opened with it.
"""
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsExpression, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRelation, QgsVectorFileWriter,
    QgsVectorLayer,
)

REPO = Path(os.environ.get("FM_REPO", Path(__file__).resolve().parents[2]))
HOLD = Path(tempfile.mkdtemp())
(HOLD / "filter_mate").symlink_to(REPO, target_is_directory=True)
sys.path.insert(0, str(HOLD))
FAILED = []
UP, LOW = "m1", "m2"
TYPES = ("cafe", "bar", "o'museum", None)
STATUS = ("todo", "done", "again")


def check(label, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + label + ("" if condition else f": {str(detail)[:600]}"), flush=True)
    if not condition:
        FAILED.append(label)


# The truth: 5 districts, 60 places (one of them in no district), 150 visits (two of no place)
DISTRICTS = [dict(id=key, name=f"D{key}") for key in range(1, 6)]
PLACES = [dict(id=key, district=None if key == 60 else 1 + key % 5, type=TYPES[key % 4], stars=key % 11,
               open=key % 3 == 0) for key in range(1, 61)]
VISITS = [dict(id=key, place=None if key > 148 else 1 + (key * 7) % 60, status=STATUS[key % 3]) for key in range(1, 151)]


def memory(name, fields, rows, geometry="Point?crs=EPSG:2154&"):
    layer = QgsVectorLayer(geometry + "&".join(f"field={field}" for field in fields), name, "memory")
    features = []
    for number, row in enumerate(rows):
        item = QgsFeature(layer.fields())
        item.setAttributes([row[field.split(":")[0]] for field in fields])
        item.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(650000 + number, 6860000)))
        features.append(item)
    assert layer.dataProvider().addFeatures(features)[0]
    layer.updateExtents()
    return layer


def stored(layer, driver, suffix):
    if driver == "memory":
        return layer
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = driver, "UTF-8"
    path = str(HOLD / f"{layer.name()}{suffix}")
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)
    assert result[0] == QgsVectorFileWriter.WriterError.NoError, result
    opened = QgsVectorLayer(path, layer.name(), "ogr")
    assert opened.isValid()
    return opened


def related(parent, parent_field, child, child_field, name=""):
    relation = QgsRelation()
    relation.setId(name or f"{parent.id()}_{child.id()}")
    relation.setName(relation.id())
    relation.setReferencedLayer(parent.id())
    relation.setReferencingLayer(child.id())
    relation.addFieldPair(child_field, parent_field)
    assert relation.isValid(), relation.validationError()
    QgsProject.instance().relationManager().addRelation(relation)


class Tab:
    def __init__(self, rows):
        self.rows, self.shown = rows, {}

    def choices(self):
        return [dict(row) for row in self.rows]

    def picks(self):
        return dict(self.shown)


class Panels:
    """The panels of a project as PanelFacets reads them."""

    _dock = None  # no FILTERING under them: nothing but their own Filter wrote their choices

    class Duos:
        def of(self, name, _modules):
            return [UP, LOW]

    class Driver:
        edits = 0

        def stamp(self, _layer_id):
            return self.edits

        changes = stamp

    def __init__(self, up, low):
        self._duos, self._driver, self._project = self.Duos(), self.Driver(), QgsProject.instance()
        self.tabs, self.applied = {UP: Tab(up), LOW: Tab(low)}, {UP: {}, LOW: {}}

    def modules(self):
        return [dict(id=name, title=name, place="top" if name == UP else "bottom", rows=tab.rows,
                     applied=self.applied[name]) for name, tab in self.tabs.items()]

    def tab(self, name):
        return self.tabs.get(name)


def run(driver, suffix):
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import runner
    from filter_mate.adapters.modules.facets import Tables
    from filter_mate.core.agent.widgets import conjuncts, recomposed
    from filter_mate.core.modules.apply_plan import FieldStep, steps
    from filter_mate.ui.controllers.panel_facets import PanelFacets, most_keys

    project = QgsProject.instance()
    project.clear()
    tag = suffix.strip(".") or "memory"
    districts = stored(memory(f"districts_{tag}", ("id:integer", "name:string(20)"), DISTRICTS), driver, suffix)
    places = stored(memory(f"places_{tag}", ("id:integer", "district:integer", "type:string(20)", "stars:integer",
                                             "open:integer"), PLACES), driver, suffix)
    visits = stored(memory(f"visits_{tag}", ("id:integer", "place:integer", "status:string(20)"), VISITS), driver, suffix)
    project.addMapLayers([districts, places, visits])
    related(districts, "id", places, "district")
    related(places, "id", visits, "place")
    d, p, v = districts.id(), places.id(), visits.id()

    def row(name, kind, layer, field="", **more):
        return dict(id=name, kind=kind, layer_id=layer, field=field, on=True, **more)
    district = row("w1", "values", d, "name", values=["D1", "D2", "D3", "D4", "D5"], chosen=["D1", "D2", "D3", "D4", "D5"])
    count = row("w2", "stat", p, aggregate="count")
    mean = row("w3", "stat", p, "stars", aggregate="mean")
    types = row("w1", "chart", p, "type", mode="categories")
    stars = row("w2", "range", p, "stars", minimum=0, maximum=10, low=0, high=10, integer=True)
    status = row("w3", "chart", v, "status", mode="categories")
    histogram = row("w4", "chart", p, "stars", mode="histogram")
    panels = Panels([district, count, mean], [types, stars, status, histogram])
    facets = PanelFacets(panels)
    up, low = panels.tabs[UP], panels.tabs[LOW]

    def reading():
        facets.turn()
        found = facets.of(f"module_{LOW}")
        assert found is not None
        return found

    def expected(chosen=(), kinds_=(), least=0, status_=()):
        """(places, visits) kept, counted here."""
        kept = [item for item in PLACES if (not chosen or f"D{item['district']}" in chosen)
                and (not kinds_ or item["type"] in kinds_) and item["stars"] >= least]
        seen = [item for item in VISITS if not status_ or item["status"] in status_]
        if status_:
            kept = [item for item in kept if item["id"] in {visit["place"] for visit in seen}]
        if chosen or kinds_ or least or status_:
            seen = [item for item in seen if item["place"] in {place["id"] for place in kept}]
        return kept, seen

    def said(bars):
        return {("others" if bar["others"] else bar["value"]): bar["count"] for bar in bars}

    def counted(items, field):
        return {value: sum(item[field] == value for item in items) for value in dict.fromkeys(i[field] for i in items)}

    def compare(when, found, chosen=(), kinds_=(), least=0, status_=()):
        kept, _seen = expected(chosen, kinds_, least, status_)
        check(f"{tag} {when}: the places left and all of them", found.figure(UP, count)[:2] == (len(kept), 60),
              (found.figure(UP, count), len(kept)))
        mean_now = sum(item["stars"] for item in kept) / len(kept) if kept else None
        got = found.figure(UP, mean)[0]
        check(f"{tag} {when}: their mean", got == mean_now or abs(got - mean_now) < 1e-9, (got, mean_now))
        others, _ = expected(chosen, (), least, status_)
        want = {value: 0 for value in TYPES} | counted(others, "type")
        check(f"{tag} {when}: a chart counts what the other choices leave", said(found.bars(LOW, types)) == want,
              (said(found.bars(LOW, types)), want))
        others, _ = expected(chosen, kinds_, 0, status_)
        numbers = found.numbers(LOW, stars).values
        check(f"{tag} {when}: a range too", sorted(item["stars"] for item in others) == list(numbers), list(numbers))
        _, seen = expected(chosen, kinds_, least, ())
        want = {value: 0 for value in STATUS} | counted(seen, "status")
        check(f"{tag} {when}: the linked layer too", said(found.bars(LOW, status)) == want,
              (said(found.bars(LOW, status)), want))
        whole = reading().bars(LOW, histogram)
        check(f"{tag} {when}: a histogram keeps its classes", len(whole) == 10 and whole[0]["low"] == 0
              and whole[-1]["high"] == 10 and sum(bar["count"] for bar in whole) == len(kept), whole)

    def write(panel):
        """What Filter does for a panel: its conditions and its links, in place of those it had."""
        module = next(item for item in panels.modules() if item["id"] == panel)
        rows = [dict(item, applied_pick=panels.tabs[panel].shown.get(item["id"])) if item["kind"] == "chart" else item
                for item in module["rows"]]
        links, left = facets.links_of(panel)
        check(f"{tag} {panel}: no link left out", not left, left)
        found = {}
        for step in steps(dict(module, rows=rows), agent_widgets.quote_field, agent_widgets.quote_value,
                          quote_value_for_layer=lambda key: agent_widgets.value_quoter(project.mapLayer(key))) + tuple(links):
            assert isinstance(step, FieldStep)
            found.setdefault(step.layer_id, []).extend(conjuncts(step.condition))
        for key in {**module["applied"], **found}:
            layer = project.mapLayer(key)
            own = runner._parts((module["applied"].get(key) or {}).get("conditions"))
            runner.write(layer, recomposed(agent_widgets.filter_of(layer), own, found.get(key, [])))
        panels.applied[panel] = {key: {"conditions": parts, "print": "", "spatial": False} for key, parts in found.items()}
        for item, changed in zip(panels.tabs[panel].rows, rows):
            item.update(changed)

    compare("nothing chosen", reading())
    check(f"{tag}: nothing is selected", all(reading().chosen(key) is None for key in (d, p, v)))
    check(f"{tag}: nothing is linked", facets.links_of(UP) == ([], {}) and facets.links_of(LOW) == ([], {}))
    check(f"{tag}: the list counts its districts", reading().value_counts(UP, district, district["values"]) == [1] * 5)

    def ids(layer, items):
        wanted = {item["id"] for item in items}
        return {feature.id() for feature in layer.getFeatures() if feature["id"] in wanted}

    district["chosen"] = ["D1", "D3"]
    up.rows[0] = district
    choice = dict(chosen=("D1", "D3"))
    compare("two districts", reading(), **choice)
    kept, seen = expected(**choice)
    check(f"{tag}: the places of the districts are selected, and their visits",
          reading().chosen(p) == ids(places, kept) and reading().chosen(v) == ids(visits, seen), reading().chosen(p))
    low.shown = {"w1": dict(values=["cafe", "o'museum"])}
    choice.update(kinds_=("cafe", "o'museum"))
    compare("and two types", reading(), **choice)
    low.rows[1]["low"] = 3
    choice.update(least=3)
    compare("and stars", reading(), **choice)
    low.shown["w3"] = dict(values=["todo"])
    choice.update(status_=("todo",))
    compare("and a status of the visits", reading(), **choice)
    before = [said(reading().bars(LOW, item)) if item["mode"] == "categories" else reading().bars(LOW, item)
              for item in (types, status, histogram)]

    write(LOW)
    kept, _ = expected((), ("cafe", "o'museum"), 3, ("todo",))
    check(f"{tag}: the lower panel filters by its own choices", places.featureCount() == len(kept),
          (places.featureCount(), len(kept)))
    compare("once the lower panel filtered", reading(), **choice)
    write(UP)
    kept, seen = expected(**choice)
    check(f"{tag}: both filtered, the layers show what the figures said",
          {feature["id"] for feature in places.getFeatures()} == {item["id"] for item in kept}
          and {feature["id"] for feature in visits.getFeatures()} == {item["id"] for item in seen}
          and {feature["name"] for feature in districts.getFeatures()} == {"D1", "D3"},
          (places.featureCount(), len(kept), visits.featureCount(), len(seen)))
    compare("once both filtered", reading(), **choice)
    after = [said(reading().bars(LOW, item)) if item["mode"] == "categories" else reading().bars(LOW, item)
             for item in (types, status, histogram)]
    check(f"{tag}: Filter changes no figure", before == after, (before, after))
    check(f"{tag}: nothing waits any more", all(reading().chosen(key) is None for key in (d, p, v)))

    # A project opened with it: nothing was read before the filter
    facets._tables = Tables()
    filters = [layer.subsetString() for layer in (districts, places, visits)]
    compare("opened filtered", reading(), **choice)
    check(f"{tag}: the layers are read as they are, on a copy", all(reading().covers(key) for key in (d, p, v))
          and filters == [layer.subsetString() for layer in (districts, places, visits)] and len(project.mapLayers()) == 3)

    low.rows[1]["low"] = 0
    choice.update(least=0)
    compare("a range opened again", reading(), **choice)
    write(LOW)
    compare("and applied", reading(), **choice)
    kept, _ = expected(**choice)
    check(f"{tag}: the layer follows", places.featureCount() == len(kept), (places.featureCount(), len(kept)))

    # Someone else filters the places too: the figures are about what that leaves
    runner.write(places, recomposed(agent_widgets.filter_of(places), (), ['"open" = 1']))
    check(f"{tag}: the filter of another is the base of the figures",
          reading().figure(UP, count)[1] == sum(item["open"] for item in PLACES), reading().figure(UP, count))

    for name in (UP, LOW):
        panels.tabs[name].shown, panels.applied[name] = {}, {}
    for layer in (districts, places, visits):
        layer.setSubsetString("")
    up.rows[0]["chosen"] = list(district["values"])
    for item in low.rows:
        item.pop("applied_pick", None)
    if driver != "ESRI Shapefile":
        places.startEditing()
        places.deleteFeature(next(places.getFeatures()).id())
        places.commitChanges()
        panels._driver.edits += 1
        check(f"{tag}: an edit is read", reading().figure(UP, count)[:2] == (59, 59), reading().figure(UP, count))
    check(f"{tag}: the keys a filter can hold", most_keys(places) == (20000 if driver in ("GPKG", "SQLite") else 2000))


def edges():
    """What cannot be read, linked or written with the others is left to itself."""
    from qgis.core import QgsPolymorphicRelation
    from filter_mate.adapters.modules import facets as engine, links
    from filter_mate.adapters.modules.panel_pass import LINKED_EDITED
    from filter_mate.ui.controllers.panel_facets import PanelFacets
    project = QgsProject.instance()
    project.clear()
    links.forget()
    places = memory("places", ("id:integer", "day:date", "type:string(20)"),
                    [dict(id=k, day="2026-12-17", type=TYPES[k % 3]) for k in range(1, 7)])
    visits = memory("visits", ("place:integer", "day:date", "about:string(20)", "status:string(20)"),
                    [dict(place=k if k < 7 else None, day="2026-12-17", about="places", status=STATUS[k % 3])
                     for k in range(1, 10)])
    project.addMapLayers([places, visits])
    related(places, "day", visits, "day")
    check("a date is not followed as a key", links.declared() == [], links.declared())
    several = QgsPolymorphicRelation()
    several.setId("several")
    several.setReferencingLayer(visits.id())
    several.setReferencedLayerField("about")
    several.setReferencedLayerExpression("@layer_name")
    several.setReferencedLayerIds([places.id()])
    several.addFieldPair("place", "id")
    project.relationManager().addPolymorphicRelation(several)
    check("nor the relations made for a polymorphic one", len(project.relationManager().relations()) == 2
          and links.declared() == [], project.relationManager().relations())
    project.relationManager().removePolymorphicRelation("several")
    related(places, "id", visits, "place")

    types = dict(id="w1", kind="chart", layer_id=places.id(), field="type", on=True, mode="categories")
    status = dict(id="w2", kind="chart", layer_id=visits.id(), field="status", on=True, mode="categories")
    panels = Panels([types], [status])
    facets = PanelFacets(panels)
    panels.tabs[LOW].shown = {"w2": dict(values=["todo"])}
    found = facets.of(f"module_{LOW}")
    wanted = {feature.id() for feature in visits.getFeatures() if feature["status"] == "todo"}
    check("a visit of no place is chosen with the others", found.chosen(visits.id()) == wanted
          and len(found.chosen(places.id())) == 2, (found.chosen(visits.id()), wanted))
    steps, left = facets.links_of(LOW)
    check("the places follow, the visits have their own condition", [step.layer_id for step in steps] == [places.id()]
          and not left, steps)
    places.startEditing()
    steps, left = facets.links_of(LOW)
    check("a linked layer being edited is left aside, and named", steps == [] and left == {"places": LINKED_EDITED}, left)
    panels.applied[LOW] = {places.id(): {"conditions": ['"id" IN (3, 6)']}}
    steps, left = facets.links_of(LOW)
    check("not when the panel filters it already", len(steps) == 1 and not left, (steps, left))
    places.rollBack()

    project.setTitle("Towns")
    made_of = {text: engine.variables_of(places, (True, text)) for text in (
        'upper("type")', 'coalesce("type", \'?\') || "id"', "@project_title", "now()", 'count("id")', '"gone"', "$area")}
    check("an expression is kept while it only depends on its feature, or on the variables it names",
          list(made_of.values()) == [(), (), (("project_title", "Towns"),), None, None, None, None], made_of)
    said, text = [], "coalesce(@project_title, 'no title') || ' ' || length(@project_title)"
    for title in ("Towns", ""):  # without a title QGIS gives none: a task reads what the project does
        project.setTitle(title)
        variables = engine.variables_of(places, (True, text))
        said.append([QgsExpression(text).evaluate(engine.evaluated_in(places, known)(places.fields()))
                     for known in (None, variables)])
    check("a task reads the title of the project as the project gives it, and none without one",
          said[0] == ["Towns 5"] * 2 and said[1][0] == said[1][1], said)

    path = HOLD / "places.csv"
    path.write_text("id,type\n" + "\n".join(f"{k},{TYPES[k % 3]}" for k in range(1, 7)), encoding="utf-8")
    texts = QgsVectorLayer(path.as_uri() + "?delimiter=,&detectTypes=yes&geomType=none", "texts", "delimitedtext")
    project.addMapLayer(texts)
    types["layer_id"] = texts.id()
    panels.applied = {UP: {texts.id(): {"conditions": ['"type" = \'cafe\'']}}, LOW: {}}
    texts.setSubsetString('"type" = \'cafe\'')
    asked = []
    planned, engine._planned = engine._planned, lambda *args: asked.append(args[0].name()) or planned(*args)
    facets.turn()
    covered = [facets.of(f"module_{UP}").covers(texts.id())]
    facets.turn()
    covered.append(facets.of(f"module_{UP}").covers(texts.id()))
    engine._planned = planned
    check("a file whose features may change ids is not counted with the others", texts.isValid()
          and covered == [False, False] and "texts" not in asked, (covered, asked))


def apart():
    """Panels that do not work together count the choices of one another, each as its own duo reads them."""
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import links
    from filter_mate.ui.controllers.panel_facets import PanelFacets, condition
    project = QgsProject.instance()
    project.clear()
    links.forget()
    places = memory("places", ("id:integer", "type:string(20)"), [dict(id=k, type=TYPES[k % 3]) for k in range(1, 13)])
    visits = memory("visits", ("id:integer", "place:integer", "status:string(20)"),
                    [dict(id=k, place=1 + k % 8, status=STATUS[k % 3]) for k in range(1, 21)])
    project.addMapLayers([places, visits])
    related(places, "id", visits, "place")
    p, v = places.id(), visits.id()
    done = {feature.id() for feature in visits.getFeatures() if feature["status"] == "done"}
    visited = {feature["place"] for feature in visits.getFeatures() if feature["status"] == "done"}
    with_done = {feature.id() for feature in places.getFeatures() if feature["id"] in visited}

    class Loose(Panels):
        """Panels that open alone, or in the pairs given."""

        def __init__(self, tabs, pairs=()):
            self._driver, self._project, self._duos = self.Driver(), QgsProject.instance(), self
            self.tabs, self.applied = {name: Tab(rows) for name, rows in tabs.items()}, {name: {} for name in tabs}
            self.pairs = [list(pair) for pair in pairs]

        def of(self, name, _modules=None):
            return next((pair for pair in self.pairs if name in pair), [name])

    def stat(name, layer):
        return dict(id=name, kind="stat", layer_id=layer, field="", on=True, aggregate="count")

    def status(*chosen):
        return dict(id="w9", kind="values", layer_id=v, field="status", on=True, values=list(STATUS), chosen=list(chosen))

    def read(facets, name):
        facets.turn()
        return facets.of(f"module_{name}")

    # the first panel is about the visits, the second about the places: a status chosen in the second hides the places without such a visit
    panels = Loose({UP: [stat("w1", v), stat("w2", v), stat("w3", p)], LOW: [stat("w1", p), stat("w2", p), status("done")]})
    facets = PanelFacets(panels)
    seen, own = read(facets, UP), read(facets, LOW)
    check("a panel about the places hides those without the visit chosen, and the other panel counts them so",
          own.kept(p) == with_done and seen.kept(p) == with_done and seen.kept(v) == done and 0 < len(with_done) < 12,
          (seen.kept(p), own.kept(p), with_done))
    check("its choice waits for Filter, and selects in the other panel too", seen.chosen(p) == with_done
          and seen.chosen(v) == done, (seen.chosen(p), seen.chosen(v)))
    steps, left = facets.links_of(LOW)
    check("its Filter writes the places kept", [step.layer_id for step in steps] == [p] and not left, (steps, left))
    asked = condition(visits, "status", ("done",))
    visits.setSubsetString(asked)
    places.setSubsetString(steps[0].condition)
    panels.applied[LOW] = {v: {"conditions": [asked], "print": "", "spatial": False},
                           p: {"conditions": [steps[0].condition], "print": "", "spatial": False}}
    panels._driver.edits += 1
    seen = read(facets, UP)
    check("once written, the other panel counts the same places and visits, and nothing waits",
          seen.kept(p) == with_done and seen.kept(v) == done and seen.chosen(p) is None
          and seen.features(UP, panels.tabs[UP].rows[2]) == (len(with_done), 12),
          (seen.kept(p), seen.chosen(p), seen.features(UP, panels.tabs[UP].rows[2])))
    for layer in (places, visits):
        layer.setSubsetString("")

    # The other way round: the second is about the visits, and hides no place; the first panel, about the places, shows them all
    panels = Loose({UP: [stat("w1", p), stat("w2", p), stat("w3", v)], LOW: [stat("w1", v), stat("w2", v), status("done")]})
    facets = PanelFacets(panels)
    seen = read(facets, UP)
    steps, left = facets.links_of(LOW)
    check("a panel about the visits hides no place, and the other panel counts them all",
          seen.kept(p) is None and seen.kept(v) == done and steps == [] and not left
          and seen.features(UP, panels.tabs[UP].rows[0]) == (12, 12), (seen.kept(p), steps))

    # A zone of another panel that waits for Filter: QGIS alone says what it leaves, so that panel is not counted, and
    # what it selects is left to it. The others still count together, and their Filter keeps its links.
    zone = dict(id="z1", kind="spatial", layer_id=p, on=True, mode="multiple", key="id", chosen=[1, 2],
                targets=[dict(layer_id=v, layer_name="visits")])
    panels = Loose({UP: [stat("w1", p), stat("w2", p), status("done")], LOW: [stat("w1", p), zone]})
    facets = PanelFacets(panels)
    seen = read(facets, UP)
    steps, left = facets.links_of(UP)
    check("a zone of another panel that waits for Filter is left to that panel, and takes no link from the others",
          agent_widgets.widget_layer(zone) is not None and seen is not None and seen.apart == frozenset((p, v))
          and seen.kept(p) == with_done and [step.layer_id for step in steps] == [p] and not left,
          (seen and seen.apart, seen and seen.kept(p), steps, left))
    check("the panel that waits with its zone reads its layers by itself", read(facets, LOW) is None)
    panels = Loose({UP: [stat("w1", p), stat("w2", v)], LOW: [stat("w1", p), zone]})
    facets = PanelFacets(panels)
    panels.applied[LOW] = {v: {"conditions": ['"place" IN (1, 2)'], "print": "", "spatial": True}}
    seen = read(facets, UP)
    check("once the zone filters, the other panel counts what its filter leaves",
          seen is not None and seen.kept(p) is None and seen.kept(v) is None)

    # A choice of another panel that cannot be counted here: what that panel wrote stays in the filters
    bars = dict(id="w8", kind="chart", layer_id=v, field="status", on=True, mode="categories", scope="extent")
    panels = Loose({UP: [stat("w1", p), stat("w2", v)], LOW: [stat("w1", p), stat("w2", p), bars, status("done")]})
    panels.tabs[LOW].shown = {"w8": dict(values=["done"])}
    kept = condition(places, "id", tuple(sorted(visited)))
    places.setSubsetString(kept)
    panels.applied[LOW] = {p: {"conditions": [kept], "print": "", "spatial": False}}
    facets = PanelFacets(panels)
    seen = read(facets, UP)
    check("the bars of another panel over the map extent are not counted, and what that panel wrote stays",
          seen is not None and seen.kept(v) is None and seen.features(UP, panels.tabs[UP].rows[0]) == (
              len(with_done), len(with_done)), seen and seen.features(UP, panels.tabs[UP].rows[0]))
    places.setSubsetString("")

    # What was read last, for a panel that has changed mates since
    panels = Loose({UP: [stat("w1", p)], LOW: [stat("w1", v), status("done")]})
    facets = PanelFacets(panels)
    read(facets, UP)
    panels.pairs = [[UP, LOW]]
    together = read(facets, UP)
    facets.turn()
    check("what was read last is of the panel with the mate it has now", facets.known(f"module_{UP}") is together)


def both_ends():
    """Two relations between the same two layers: a cable holds the structure it starts from and the one it ends at. A
    status of the cables keeps those cables and the structures at either end; a type of structure, the cables that
    start or end at one (a status kept no cable at all, and Filter had nothing to filter by: 21/12/2026)."""
    from filter_mate.adapters.modules import links
    from filter_mate.core.agent.widgets import conjuncts
    from filter_mate.core.modules import choosers as core
    from filter_mate.ui.controllers.panel_facets import PanelFacets
    project = QgsProject.instance()
    kinds_ = ("chamber", "pole", "cabinet")
    nodes = [dict(id=key, type=kinds_[key % 3]) for key in range(1, 31)]
    # Along a street, from one structure to the next; the last cable ends at a house, which is no structure
    lines = [dict(id=key, start_id=key, end_id=None if key == 29 else key + 1, status=("todo", "bp", "built")[key % 4 % 3])
             for key in range(1, 30)]
    for driver, suffix in (("memory", ""), ("GPKG", ".gpkg")):
        project.clear()
        links.forget()
        tag = f"both ends, {driver}"
        structures = stored(memory("structures_ends", ("id:integer", "type:string(20)"), nodes), driver, suffix)
        cables = stored(memory("cables_ends", ("id:integer", "start_id:integer", "end_id:integer", "status:string(20)"),
                               lines), driver, suffix)
        project.addMapLayers([structures, cables])
        related(structures, "id", cables, "start_id", "cables_start")
        related(structures, "id", cables, "end_id", "cables_end")
        s, c = structures.id(), cables.id()
        count = dict(id="w1", kind="stat", layer_id=s, field="", on=True, aggregate="count")
        types = dict(id="w2", kind="chart", layer_id=s, field="type", on=True, mode="categories")
        status = dict(id="w1", kind="chart", layer_id=c, field="status", on=True, mode="categories")
        panels = Panels([count, types], [status])
        facets = PanelFacets(panels)

        def reading():
            facets.turn()
            found = facets.of(f"module_{LOW}")
            assert found is not None
            return found

        def fids(layer, keys):
            return {feature.id() for feature in layer.getFeatures() if feature["id"] in keys}

        def said(bars):
            return {bar["value"]: bar["count"] for bar in bars}

        def counted(items, field, values):
            return {value: sum(item[field] == value for item in items) for value in values}

        def left_by(layer, condition):
            assert layer.setSubsetString(condition), condition
            found = {feature["id"] for feature in layer.getFeatures()}
            layer.setSubsetString("")
            return found

        check(f"{tag}: the two relations are read", len(links.between([structures, cables], project)) == 2,
              links.between([structures, cables], project))
        check(f"{tag}: nothing chosen selects nothing", reading().chosen(c) is None and reading().chosen(s) is None)

        bp = [line for line in lines if line["status"] == "bp"]
        ends = {key for line in bp for key in (line["start_id"], line["end_id"]) if key is not None}
        panels.tabs[LOW].shown = {"w1": dict(values=["bp"])}
        found = reading()
        check(f"{tag}: a status selects its cables", found.chosen(c) == fids(cables, {line["id"] for line in bp})
              and 0 < len(bp) < len(lines), (found.chosen(c), len(bp)))
        check(f"{tag}: and the structures at either end of one", found.chosen(s) == fids(structures, ends)
              and len(bp) < len(ends) < len(nodes), (found.chosen(s), sorted(ends)))
        want = counted([node for node in nodes if node["id"] in ends], "type", kinds_)
        check(f"{tag}: the chart of the structures counts them", said(found.bars(UP, types)) == want
              and found.figure(UP, count)[:2] == (len(ends), len(nodes)), (said(found.bars(UP, types)), want))
        check(f"{tag}: its own chart keeps all its bars", said(found.bars(LOW, status)) == counted(
            lines, "status", ("todo", "bp", "built")), said(found.bars(LOW, status)))
        steps, left = facets.links_of(LOW)
        check(f"{tag}: Filter writes those structures, in one condition", [step.layer_id for step in steps] == [s]
              and not left and left_by(structures, steps[0].condition) == ends, (steps, left))

        poles = {node["id"] for node in nodes if node["type"] == "pole"}
        at_poles = [line for line in lines if line["start_id"] in poles or line["end_id"] in poles]
        panels.tabs[LOW].shown, panels.tabs[UP].shown = {}, {"w2": dict(values=["pole"])}
        found = reading()
        check(f"{tag}: a type of structure selects the cables that start or end at one",
              found.chosen(c) == fids(cables, {line["id"] for line in at_poles}) and found.chosen(s) == fids(
                  structures, poles) and len(poles) < len(at_poles) < len(lines), (found.chosen(c), len(at_poles)))
        check(f"{tag}: the chart of the cables counts them", said(found.bars(LOW, status)) == counted(
            at_poles, "status", ("todo", "bp", "built")), said(found.bars(LOW, status)))
        steps, left = facets.links_of(UP)
        check(f"{tag}: Filter writes either end of the cables, in one condition", [step.layer_id for step in steps] == [c]
              and not left and len(conjuncts(steps[0].condition)) == 1 and " OR " in steps[0].condition
              and left_by(cables, steps[0].condition) == {line["id"] for line in at_poles}, (steps, left))

        panels.tabs[LOW].shown = {"w1": dict(values=["bp"])}
        found = reading()
        both = [line for line in at_poles if line["status"] == "bp"]
        check(f"{tag}: the two choices are crossed", found.chosen(c) == fids(cables, {line["id"] for line in both})
              and 0 < len(both) < len(bp), (found.chosen(c), len(both)))

        card = core.make_record(dict(id="w1", kind="record", layer_id=s, layer_name=structures.name(), field="type",
                                     title="", on=True), key="id", fields=[],
                                related=dict(layer_id=c, layer_name=cables.name(), fields=["id", "status"]))
        told = PanelFacets(Panels([core.choose(card, 2, "cabinet")], [count])).of(f"module_{UP}")
        shown = told.record(UP, core.choose(card, 2, "cabinet")) if told is not None else None
        check(f"{tag}: the card of a structure tells the cable that ends there and the one that starts there",
              shown is not None and shown.key == 2 and shown.linked_count == 2
              and sorted(line[0] for line in shown.linked) == [1, 2], shown)


def choosers():
    """The widgets that choose one feature, or show it: the keys they refuse, what they write, what they show."""
    from qgis.PyQt.QtCore import QDateTime, Qt
    from filter_mate.adapters.agent import agent_widgets
    from filter_mate.adapters.modules import chooser_rows, facets as engine, links
    from filter_mate.core.modules import choosers as core, kinds
    from filter_mate.core.modules.errors import WidgetError
    from filter_mate.ui.controllers.panel_facets import PanelFacets
    project = QgsProject.instance()
    project.clear()
    links.forget()
    spots = [dict(id=key, name=f"P{key:02}", district=1 + key % 3, open=key % 3 == 0,
                  seen=QDateTime.fromString(f"2026-12-{1 + key % 2:02}T10:00:00", Qt.DateFormat.ISODate))
             for key in range(1, 13)]
    fields = ("id:integer", "name:string(20)", "district:integer", "open:boolean", "seen:datetime")
    places = memory("spots", fields, spots)
    districts = memory("areas", ("id:integer", "name:string(20)"), [dict(id=key, name=f"D{key}") for key in (1, 2, 3)])
    visits = memory("calls", ("place:integer", "day:date", "status:string(20)"), [
        dict(place=1, day=None, status="todo"), dict(place=1, day="2026-01-05", status="done"),
        dict(place=1, day="2026-03-01", status="todo"), dict(place=2, day="2026-02-01", status="done")])
    project.addMapLayers([places, districts, visits])
    related(districts, "id", places, "district")
    related(places, "id", visits, "place")

    def options(kind, field, **args):
        return chooser_rows.options(kind, places, field, args, project.mapLayer, project)

    def refused(kind, field, **args):
        try:
            options(kind, field, **args)
        except WidgetError as exc:
            return str(exc)
        return ""
    check("a list chooses by the values of a field that has few", options("pick", "open")["key"] == "open",
          options("pick", "open"))
    check("not by a date and time, written otherwise in each file", options("pick", "seen")["key"] == "id",
          options("pick", "seen"))
    check("a date and time asked as a key is refused", "time" in refused("pick", "name", key="seen"),
          refused("pick", "name", key="seen"))
    check("a key several features share cannot tell one of them", "Several" in refused("record", "name", key="district")
          and "Several" in refused("pick", "name", key="district") and not refused("pick", "district", key="district"),
          (refused("record", "name", key="district"), refused("pick", "district", key="district")))
    check("the order of the results takes yes or no, and a whole number of lines",
          "descending" in refused("results", "name", descending="false") and "lines" in refused(
              "results", "name", lines="10") and "lines" in refused("results", "name", lines=True)
          and options("results", "name", descending=False, lines=10, sort="title", fields=[])
          == dict(sort=core.TITLE, descending=False, lines=10, key="id", fields=[]),
          options("results", "name", descending=False, lines=10, sort="title", fields=[]))
    gone = memory("elsewhere", ("place:integer",), [dict(place=1)])
    project.addMapLayer(gone)
    check("a linked layer the widget had stays when its relation is away, a new one needs it",
          "links" in refused("record", "name", related=dict(layer=gone.id(), fields=[]))
          and options("record", "name", related=dict(layer=gone.id(), fields=[], held=True))["related"]["layer_id"]
          == gone.id(), refused("record", "name", related=dict(layer=gone.id(), fields=[])))

    def entry(name, kind, layer, field):
        return dict(id=name, kind=kind, layer_id=layer.id(), layer_name=layer.name(), field=field, title="", on=True)
    wanted = sum(item["open"] for item in spots)
    for driver, suffix in (("memory", ""), ("GPKG", ".gpkg"), ("ESRI Shapefile", ".shp"), ("GeoJSON", ".geojson"),
                           ("SQLite", ".sqlite")):
        layer = stored(memory(f"spots_{driver[:4].strip().lower()}", fields, spots), driver, suffix)
        project.addMapLayer(layer)
        pick = core.make_pick(entry("w1", "pick", layer, "open"), key="open")
        panels = Panels([pick], [dict(entry("w2", "stat", layer, ""), aggregate="count")])
        found = PanelFacets(panels).of(f"module_{UP}")
        offered = found.options(UP, pick) if found is not None else []
        yes = next((key for key, _name in offered if key in (True, 1, "1", "T", "true")), None)
        chosen = core.choose(pick, yes, "Yes")
        condition = kinds.get("pick").condition(chosen, agent_widgets.quote_field, agent_widgets.value_quoter(layer))
        written = layer.setSubsetString(condition)
        kept = sum(1 for _feature in layer.getFeatures()) if written else -1
        layer.setSubsetString("")
        panels.tabs[UP].rows = [chosen]
        facets = PanelFacets(panels)
        counted = facets.of(f"module_{UP}")
        check(f"{driver}: yes chosen in a list filters the features that say yes", len(offered) == 2 and kept == wanted
              and counted is not None and len(counted.kept(layer.id())) == wanted, (offered, condition, kept, wanted))

    linked = dict(layer_id=visits.id(), layer_name="calls", fields=["day", "status"])
    card = core.make_record(entry("w1", "record", places, "name"), key="id", fields=["district"], related=linked)
    lines = core.make_results(entry("w2", "results", places, "name"), key="id", related=linked, sort=core.TITLE)
    panels = Panels([card], [lines])

    def reading():
        return PanelFacets(panels).of(f"module_{UP}")
    found = reading()
    first = found.record(UP, card)
    check("a card tells the last linked features first, those without a day after them", first.key == 1
          and [line[0] for line in first.linked] == ["2026-03-01", "2026-01-05", None], first)
    panels.tabs[LOW].rows = [core.choose(lines, 5, "P05")]
    found = reading()
    check("the card shows the feature chosen in the results beside it", found.record(UP, card).key == 5
          and found.shown(LOW, panels.tabs[LOW].rows[0]) == 5, found.record(UP, card))
    panels.tabs[LOW].rows = [lines]
    away = core.choose(card, 999, "Closed since")
    panels.tabs[UP].rows = [away]
    found = reading()
    left = found.record(UP, away)
    check("a card whose feature is gone says its name, and leads to those left", left is not None
          and (left.key, left.title, left.values, left.place, left.after) == (999, "Closed since", [], None, (1, "P01"))
          and found.kept(places.id()) == frozenset(), left)

    held = engine.variables_of(places, (True, "x($geometry)"), 1)
    places.startEditing()
    moving = [engine.variables_of(places, (True, "x($geometry)"), moved) for moved in (1, 2, None)]
    places.rollBack()
    check("what is read of a geometry is read again when one moved while its layer is edited", held == ()
          and moving[0] != moving[1] and None not in moving[:2] and moving[2] is None, (held, moving))

    area = core.make_pick(entry("w1", "pick", districts, "name"), key="id")
    panels = Panels([area], [dict(entry("w2", "stat", places, ""), aggregate="count")])
    most, engine.MOST_TOGETHER = engine.MOST_TOGETHER, len(spots)
    try:
        found = PanelFacets(panels).of(f"module_{UP}")
    finally:
        engine.MOST_TOGETHER = most
    check("with too many features together, the layer the duo is about is the one counted", found is not None
          and found.covers(places.id()) and not found.covers(districts.id()), found and found.layers)


def speed():
    """100 000 places and as many visits: a click is answered at once."""
    from filter_mate.ui.controllers.panel_facets import PanelFacets
    project = QgsProject.instance()
    project.clear()
    places = memory("many", ("id:integer", "type:string(20)"), [dict(id=k, type=f"t{k % 9}") for k in range(100_000)])
    visits = memory("visits", ("place:integer", "status:string(20)"),
                    [dict(place=k, status=STATUS[k % 3]) for k in range(100_000)])
    project.addMapLayers([places, visits])
    related(places, "id", visits, "place")
    types = dict(id="w1", kind="chart", layer_id=places.id(), field="type", on=True, mode="categories")
    status = dict(id="w2", kind="chart", layer_id=visits.id(), field="status", on=True, mode="categories")
    panels = Panels([], [types, status])
    facets = PanelFacets(panels)
    started = time.monotonic()
    facets.of(f"module_{LOW}").bars(LOW, types)
    first = time.monotonic() - started
    panels.tabs[LOW].shown = {"w1": dict(values=["t1", "t2"])}
    started = time.monotonic()
    facets.turn()
    found = facets.of(f"module_{LOW}")
    bars = found.bars(LOW, types), found.bars(LOW, status)
    found.chosen(places.id()), found.chosen(visits.id())
    then = time.monotonic() - started
    print(f"METRIC 200 000 features read in {first:.2f} s, a choice answered in {then:.2f} s", flush=True)
    check("a choice among 200 000 features is answered in a second and a half", then < 1.5 and len(bars[1]) == 3, then)


def tasks():
    """A long layer is read in a task: the figures are those read at once, for the filter and the data of that time."""
    from qgis.PyQt.QtCore import QCoreApplication
    from filter_mate.adapters.modules.long_reads import MOST_AT_ONCE, Waits
    from filter_mate.ui.controllers.panel_facets import PanelFacets
    project = QgsProject.instance()
    project.clear()
    count = MOST_AT_ONCE + 10_000
    made = memory("long", ("id:integer", "type:string(20)", "stars:integer"),
                  [dict(id=key, type=TYPES[key % 4], stars=key % 11) for key in range(1, count + 1)])
    for driver, suffix in (("GPKG", ".gpkg"), ("ESRI Shapefile", ".shp"), ("SQLite", ".sqlite"), ("memory", "")):
        layer = stored(made, driver, suffix)
        project.addMapLayer(layer)
        types = dict(id="w1", kind="chart", layer_id=layer.id(), field="type", on=True, mode="categories")
        stars = dict(id="w2", kind="chart", layer_id=layer.id(), field="stars", on=True, mode="histogram")
        panels, over = Panels([types], [stars]), []
        panels._driver.read_over = lambda: over.append(1)
        panels.tabs[UP].shown = {"w1": dict(values=["cafe"])}
        facets = PanelFacets(panels)

        def figures(found):
            return found and (found.bars(UP, types), found.bars(LOW, stars), sorted(found.chosen(layer.id()) or ()))

        def ask():
            """The figures, None while a task reads them."""
            facets.turn()
            try:
                with facets.in_tasks():
                    return figures(facets.of(f"module_{UP}"))
            except Waits:
                return None

        def beat(seconds=.0):
            limit = time.monotonic() + seconds
            QCoreApplication.processEvents()
            while time.monotonic() < limit:
                time.sleep(.002)
                QCoreApplication.processEvents()

        def read_in_task(meanwhile=lambda: None):
            """``(the figures, how many readings were over, the longest time the event loop was held)``"""
            facets.forget()
            over.clear()
            shown, told, longest, limit = ask(), 0, 0.0, time.monotonic() + 60
            waited = shown is None
            meanwhile()
            while shown is None and time.monotonic() < limit:
                before = time.monotonic()
                beat(.005)
                longest = max(longest, time.monotonic() - before)
                if len(over) > told:
                    told, shown = len(over), ask()
            return shown, waited, longest

        def same(label, meanwhile=lambda: None):
            shown, waited, longest = read_in_task(meanwhile)
            truth = figures(PanelFacets(panels).of(f"module_{UP}"))
            check(f"{driver}: {label}", waited and truth is not None and shown == truth,
                  (waited, shown and shown[:2], truth and truth[:2]))
            print(f"METRIC {driver}, {label}: held {longest * 1000:.0f} ms at most", flush=True)
        same("read in a task as it is at once")
        check(f"{driver}: read once", ask() is not None and len(over) == 1, over)
        same("a filter set while it is read", lambda: layer.setSubsetString("\"stars\" > 5"))
        layer.setSubsetString("")
        ask()
        same("two filters set while it is read", lambda: (
            beat(.05), layer.setSubsetString("\"stars\" > 5"), beat(.05), ask(), layer.setSubsetString("\"stars\" < 5")))
        condition = "\"type\" = 'cafe'"
        layer.setSubsetString(condition)
        panels.applied[UP] = {layer.id(): dict(conditions=[condition], base="", print="")}
        same("a project opened with the filter of the panel written")
        layer.setSubsetString("")
        panels.applied[UP] = {}
        if driver != "SQLite" and layer.startEditing():
            def edit():
                panels._driver.edits += 1
                key = next(iter(layer.getFeatures())).id()
                layer.changeAttributeValue(key, layer.fields().indexOf("type"), "bar")
                layer.deleteFeature(next(feature.id() for feature in layer.getFeatures() if feature.id() != key))
            same("a feature changed and another deleted while it is read", edit)
            layer.rollBack()
            panels._driver.edits += 1
        facets.forget()
        ask()
        over.clear()
        facets.forget()  # the last panel closed
        beat(1.0)
        check(f"{driver}: a reading given up gives nothing", over and not facets.reads._found, (over, facets.reads._found))
        ask()
        project.removeMapLayer(layer.id())
        beat(1.0)
        check(f"{driver}: a layer removed while it is read", facets.reads._key is None and not facets.reads._found,
              (facets.reads._key, facets.reads._found))


def same_file():
    """A long layer is read whole while another layer of its GeoPackage is given its first filter: the task opened the
    file without its tables two times out of three, and read no feature (``long_reads.read_in``)."""
    from qgis.PyQt.QtCore import QCoreApplication
    from filter_mate.adapters.modules.facets import Tables
    from filter_mate.adapters.modules.long_reads import MOST_AT_ONCE, LongReads, Waits
    project = QgsProject.instance()
    project.clear()
    made = memory("long", ("id:integer", "stars:integer"),
                  [dict(id=key, stars=key % 11) for key in range(1, MOST_AT_ONCE + 10_001)])
    options, whole = QgsVectorFileWriter.SaveVectorOptions(), HOLD / "whole.gpkg"
    for options.layerName in ("read", "filtered"):
        QgsVectorFileWriter.writeAsVectorFormatV3(made, str(whole), project.transformContext(), options)
        options.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    found = []
    for number in range(30):
        path = shutil.copy(whole, HOLD / f"file{number}.gpkg")
        layer, other = (QgsVectorLayer(f"{path}|layername={name}", name, "ogr") for name in ("read", "filtered"))
        project.addMapLayers([layer, other])
        tables, limit = Tables(LongReads(lambda: None)), time.monotonic() + 20
        tables.in_tasks = True
        table = None
        while table is None and time.monotonic() < limit:
            try:
                table = tables.table(layer, (), [(False, "stars")], 1)
            except Waits:
                if not other.subsetString():
                    other.setSubsetString("\"stars\" > 5")
                time.sleep(.002)
                QCoreApplication.processEvents()
        found.append(table and len(table.ids))
        project.clear()
    check("a layer is read whole while another one of its GeoPackage is filtered", set(found) == {made.featureCount()}, found)


def nothing_there():
    """No feature read in a task: 0 is said of a layer whose filter leaves none and of a part of the map without one, and
    never of a GeoPackage QGIS could not read."""
    from qgis.core import QgsFeatureRequest, QgsRectangle
    from qgis.PyQt.QtCore import QCoreApplication
    from filter_mate.adapters.modules import long_reads
    from filter_mate.adapters.qgis.async_query import submit_query
    project = QgsProject.instance()
    project.clear()
    made = memory("some", ("id:integer", "stars:integer"), [dict(id=key, stars=key % 11) for key in range(1, 5_001)])

    class Silent(QgsFeatureRequest):
        """Finds no feature, wherever it looks."""

        def __init__(self):
            super().__init__()
            self.setLimit(0)
    away = QgsRectangle(-9e6, -9e6, -8e6, -8e6)

    def read(layer, request):
        """``(what the task found, how many times it asked for features, whether it failed)``"""
        owner, state, file, asked = type("Owner", (), {})(), {}, long_reads.geopackage(layer), []

        def compute(task):
            features = task.features
            task.features = lambda *given: asked.append(1) or features(*given)
            return long_reads.read_in(task, request, lambda found: sum(1 for _feature in found), file)
        task = submit_query(owner, "_slot", layer, "x", compute, lambda found: state.update(found=found))
        task.when_settled(lambda: state.update(over=True))
        limit = time.monotonic() + 30
        while "over" not in state and time.monotonic() < limit:
            QCoreApplication.processEvents()
            time.sleep(.002)
        return state.get("found"), len(asked), task.error is not None
    for driver, suffix, times in (("GPKG", ".gpkg", 4), ("ESRI Shapefile", ".shp", 1)):
        layer = stored(made, driver, suffix)
        project.addMapLayer(layer)
        check(f"{driver}: all of it", read(layer, QgsFeatureRequest()) == (5_000, 1, False))
        found = read(layer, QgsFeatureRequest().setFilterRect(away))
        check(f"{driver}: a part of the map without a feature", found == (0, times, False), found)
        layer.setSubsetString("\"stars\" > 50")
        found = read(layer, QgsFeatureRequest())
        check(f"{driver}: a filter that leaves none", found == (0, 1, False), found)
        if driver == "GPKG":
            layer.setSubsetString("")
            long_reads.QgsFeatureRequest = Silent
            found = read(layer, QgsFeatureRequest().setFilterRect(away))
            long_reads.QgsFeatureRequest = QgsFeatureRequest
            check(f"{driver}: nothing, and a file that does not answer", found[0] is None and found[2], found)


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    print("QGIS", Qgis.QGIS_VERSION, flush=True)
    for name, ending in (("GPKG", ".gpkg"), ("memory", ""), ("ESRI Shapefile", ".shp"), ("SQLite", ".sqlite")):
        try:
            run(name, ending)
        except Exception:
            check(f"{name}: no error", False, traceback.format_exc()[-1500:])
    for one in (edges, apart, both_ends, choosers, speed, tasks, same_file, nothing_there):
        try:
            one()
        except Exception:
            check(f"{one.__name__}: no error", False, traceback.format_exc()[-1500:])
    print(f"{len(FAILED)} failed", flush=True)
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)
