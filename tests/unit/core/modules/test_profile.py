"""Panels proposed from a description of the project: read-only, deterministic, built by the model's constructors."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys

import pytest

from core.modules import model, profile
from core.modules.cross import MAX_TARGETS
from core.modules.profile import (BOOLEAN, INTEGER, LINE, NONE, POINT, POLYGON, REAL, TEXT, FieldProfile,
                                  LayerProfile, ProjectProfile, RelationProfile, propose, to_module)
from core.modules.widget_types import MAX_VALUES

pytestmark = pytest.mark.unit
AREA = (0.0, 0.0, 10_000.0, 10_000.0)


def key():
    return FieldProfile("id", INTEGER, technical=True, distinct=None, minimum=1, maximum=99_999)


def codes(name, count, alias=""):
    values = tuple(f"{name.upper()}-{n}" for n in range(1, count + 1))
    return FieldProfile(name, TEXT, alias=alias, distinct=count, values=values)


def labels(name, count):
    return FieldProfile(name, TEXT, distinct=count, capped=count > profile.MAX_ZONE_FEATURES)


def zones(layer_id, name, count, *more):
    return LayerProfile(layer_id, name, POLYGON, count, AREA, key="id",
                        fields=(key(), labels("nom", count), codes("code_nro", 4)) + more)


def fibre():
    """Three levels of nested zones, connection points, cables, buildings and a cadastre web service."""
    status = FieldProfile("statut", TEXT, distinct=3, values=("installé", "prévu", "à reprendre"))
    return ProjectProfile(layers=(
        zones("nro", "NRO", 4),
        zones("sro", "SRO", 40),
        zones("zapbo", "ZAPBO", 600, status),
        LayerProfile("pbo", "Points de branchement", POINT, 5000, (10, 10, 9990, 9990), key="id", fields=(
            key(), codes("code_nro", 4), status,
            FieldProfile("nb_prises", INTEGER, distinct=24, values=None, minimum=1, maximum=24))),
        LayerProfile("cables", "Câbles", LINE, 8000, AREA, key="id", fields=(
            key(), codes("code_nro", 4), status,
            FieldProfile("longueur", REAL, distinct=profile.MAX_ZONE_FEATURES, capped=True, minimum=0.5, maximum=1200),
            FieldProfile("capacite", INTEGER, distinct=6, values=(12, 24, 48, 72, 144, 288), minimum=12, maximum=288))),
        LayerProfile("bati", "Bâtiments", POLYGON, 20_000, AREA, key="id", fields=(
            key(), codes("code_nro", 4),
            FieldProfile("type", TEXT, distinct=5, values=("maison", "immeuble", "local", "école", "mairie")),
            FieldProfile("nb_logements", INTEGER, distinct=80, minimum=1, maximum=120),
            FieldProfile("uuid", TEXT, distinct=profile.MAX_ZONE_FEATURES, capped=True, technical=True))),
        LayerProfile("cadastre", "Cadastre (WFS)", POLYGON, None, AREA, remote=True, key="gml_id",
                     fields=(FieldProfile("gml_id", TEXT, technical=True),)),
    ))


def survives_the_model(proposal, modules=()):
    module = to_module(proposal, modules)
    assert model.with_module(list(modules), module)[-1] == module
    assert model.parse(model.dumps(list(modules) + [module]))[0][-1] == module
    return module


def test_the_fibre_project_gets_zones_a_shared_field_and_an_exploration():
    found = propose(fibre())
    assert found.reason == ""
    assert [p.kind for p in found.proposals] == [profile.ZONES, profile.SHARED_FIELD, profile.EXPLORE]
    zones_panel, shared, explore = found.proposals
    assert zones_panel.title == "Zones" and zones_panel.reason == "NRO → SRO → ZAPBO → 4 network layers."
    assert [row["layer_id"] for row in zones_panel.rows] == ["nro", "sro", "zapbo"]
    assert all(row["kind"] == "spatial" and row["options"]["expression"] == '"nom"' for row in zones_panel.rows)
    targets = [[t["layer_id"] for t in row["options"]["targets"]] for row in zones_panel.rows]
    network = ["bati", "cables", "pbo", "cadastre"]  # the most features first, a count unknown last
    assert targets == [["sro", "zapbo"] + network, ["zapbo"] + network, network]
    centroids = {t["layer_id"]: t["centroid"] for t in zones_panel.rows[0]["options"]["targets"]}
    assert centroids == dict(sro=True, zapbo=True, bati=True, cables=True, pbo=False, cadastre=True)
    assert shared.title == "By code_nro" and "each filtered by its own code_nro field" in shared.reason
    assert [row["layer_id"] for row in shared.rows] == ["bati", "cables", "pbo", "zapbo", "sro", "nro"]
    assert {row["kind"] for row in shared.rows} == {"values"}
    assert explore.title == "Explore Bâtiments"
    assert [(row["kind"], row["field"]) for row in explore.rows] == [
        ("stat", ""), ("chart", "type"), ("range", "nb_logements")]
    assert not any(p.auto for p in found.proposals), "a choice selects, Filter filters"
    for proposal in found.proposals:
        module = survives_the_model(proposal)
        assert module["title"] == proposal.title and len(module["rows"]) == len(proposal.rows)
    spatial = to_module(zones_panel)["rows"][0]
    assert spatial["settings"]["geometric_predicates"] == ["Intersect"] and spatial["key"] == "id"
    assert spatial["mode"] == "multiple_selection" and spatial["filter_source"] is True


def test_the_same_project_always_gives_the_same_panels():
    first, second = propose(fibre()), propose(fibre())
    assert first == second
    assert [to_module(p) for p in first.proposals] == [to_module(p) for p in second.proposals]


def test_proposals_fit_the_panels_the_project_already_has():
    project = fibre()
    taken = []
    for number in range(model.MAX_MODULES - 2):
        taken = model.with_module(taken, model.make_module(taken, f"Mine {number}"))
    found = propose(project, taken)
    assert [p.kind for p in found.proposals] == [profile.ZONES, profile.SHARED_FIELD]
    built = taken
    for proposal in found.proposals:
        built = model.with_module(built, survives_the_model(proposal, built))
    assert len(built) == model.MAX_MODULES
    for number in range(2):
        taken = model.with_module(taken, model.make_module(taken, f"Mine {number}"))
    full = propose(project, taken)
    assert full.proposals == () and str(model.MAX_MODULES) in full.reason
    assert propose(project, limit=0).proposals == ()
    assert len(propose(project, limit=1).proposals) == 1


def test_a_panel_already_there_is_not_proposed_again():
    project = fibre()
    zones_panel = propose(project).proposals[0]
    modules = model.with_module([], to_module(zones_panel))
    again = propose(project, modules)
    assert [p.kind for p in again.proposals] == [profile.SHARED_FIELD, profile.EXPLORE]
    every = []
    for proposal in propose(project).proposals:
        every = model.with_module(every, to_module(proposal, every))
    nothing = propose(project, every)
    assert nothing.proposals == () and nothing.reason


def test_a_remote_layer_is_a_target_never_a_source():
    project = fibre()
    remote_zones = replace(project.layers[0], remote=True)
    found = propose(replace(project, layers=(remote_zones,) + project.layers[1:]))
    zones_panel = found.proposals[0]
    assert [row["layer_id"] for row in zones_panel.rows] == ["sro", "zapbo"]
    assert "nro" in [t["layer_id"] for t in zones_panel.rows[0]["options"]["targets"]]
    assert all(row["layer_id"] not in ("nro", "cadastre") for p in found.proposals for row in p.rows)


def test_a_protected_layer_is_never_filtered():
    project = fibre()
    protected = replace(project.layers[5], protected=True)  # the buildings
    found = propose(replace(project, layers=project.layers[:5] + (protected,) + project.layers[6:]))
    zones_panel, shared, explore = found.proposals
    assert "bati" not in [t["layer_id"] for row in zones_panel.rows for t in row["options"]["targets"]]
    assert "bati" not in [row["layer_id"] for row in shared.rows]
    # Shown, never filtered: its number and its chart, no range.
    assert explore.title == "Explore Bâtiments" and [row["kind"] for row in explore.rows] == ["stat", "chart"]


def test_zone_levels_need_fewer_features_a_label_and_an_extent_that_holds_others():
    project = fibre()
    no_label = replace(project.layers[1], fields=(key(), codes("code_nro", 4)))
    found = propose(replace(project, layers=project.layers[:1] + (no_label,) + project.layers[2:]))
    assert [row["layer_id"] for row in found.proposals[0].rows] == ["nro", "zapbo"]
    elsewhere = replace(project.layers[0], extent=(50_000.0, 50_000.0, 60_000.0, 60_000.0))
    found = propose(replace(project, layers=(elsewhere,) + project.layers[1:]))
    assert [row["layer_id"] for row in found.proposals[0].rows] == ["sro", "zapbo"]
    without_key = replace(project.layers[0], key="")
    flat = replace(project.layers[0], extent=(0.0, 0.0, 10_000.0, 0.0))
    for broken in (without_key, flat, replace(project.layers[0], feature_count=None),
                   replace(project.layers[0], feature_count=1)):
        found = propose(replace(project, layers=(broken,) + project.layers[1:]))
        assert found.proposals[0].rows[0]["layer_id"] == "sro"


def test_targets_and_rows_stay_within_the_limits_of_the_model():
    points = tuple(LayerProfile(f"p{n:02d}", f"Points {n:02d}", POINT, 1000 + n, AREA, key="id",
                                fields=(key(), codes("secteur", 6)))
                   for n in range(MAX_TARGETS + 10))
    project = ProjectProfile(layers=(zones("z1", "Zones", 10), zones("z2", "Sous-zones", 100)) + points)
    found = propose(project)
    zones_panel = next(p for p in found.proposals if p.kind == profile.ZONES)
    first = zones_panel.rows[0]["options"]["targets"]
    assert len(first) == MAX_TARGETS and first[0]["layer_id"] == "z2" and first[1]["layer_id"] == "p59"
    shared = next(p for p in found.proposals if p.kind == profile.SHARED_FIELD)
    assert len(shared.rows) == model.MAX_ROWS and shared.title == "By secteur"
    for proposal in found.proposals:
        survives_the_model(proposal)


def test_values_need_few_values_and_never_an_identifier():
    many = tuple(range(MAX_VALUES + 1))
    layers = tuple(LayerProfile(f"l{n}", f"Layer {n}", POINT, 100, AREA, key="id", fields=(
        FieldProfile("code", INTEGER, distinct=MAX_VALUES + 1, capped=True),
        FieldProfile("ref", INTEGER, distinct=MAX_VALUES + 1, values=many),
        FieldProfile("zone_id", INTEGER, distinct=5, values=(1, 2, 3, 4, 5), technical=True),
        FieldProfile("etat", TEXT, distinct=MAX_VALUES, values=tuple(f"e{v}" for v in range(MAX_VALUES))))
    ) for n in range(3))
    found = propose(ProjectProfile(layers=layers))
    shared = [p for p in found.proposals if p.kind == profile.SHARED_FIELD]
    assert [p.title for p in shared] == ["By etat"]
    assert {row["field"] for row in shared[0].rows} == {"etat"}
    assert all(len(row["options"]["values"]) == MAX_VALUES for row in shared[0].rows)


def test_a_shared_field_is_found_by_its_alias_or_a_relation():
    def layer(layer_id, field):
        return LayerProfile(layer_id, layer_id.title(), POINT, 100, AREA, fields=(field,))

    statuses = ("a", "b", "c")
    by_alias = ProjectProfile(layers=(
        layer("one", FieldProfile("STATUT", TEXT, distinct=3, values=statuses)),
        layer("two", FieldProfile("st", TEXT, alias="statut", distinct=3, values=statuses)),
        layer("three", FieldProfile("other", TEXT, distinct=3, values=statuses))))
    shared = [p for p in propose(by_alias).proposals if p.kind == profile.SHARED_FIELD]
    assert len(shared) == 1 and {row["layer_id"] for row in shared[0].rows} == {"one", "two"}
    # Two of four layers are not "most layers"; a relation of the project links them all the same.
    unrelated = ProjectProfile(layers=(
        layer("parent", FieldProfile("code", TEXT, distinct=3, values=statuses)),
        layer("child", FieldProfile("code_parent", TEXT, distinct=3, values=statuses)),
        layer("x", FieldProfile("x", TEXT, distinct=3, values=statuses)),
        layer("y", FieldProfile("y", TEXT, distinct=3, values=statuses))))
    assert not [p for p in propose(unrelated).proposals if p.kind == profile.SHARED_FIELD]
    related = replace(unrelated, relations=(RelationProfile("parent", "code", "child", "code_parent"),))
    shared = [p for p in propose(related).proposals if p.kind == profile.SHARED_FIELD]
    assert len(shared) == 1 and [row["field"] for row in shared[0].rows] == ["code_parent", "code"]


def test_a_single_layer_is_explored_and_its_current_layer_preferred():
    layer = LayerProfile("trees", "Arbres", POINT, 300, AREA, key="id", fields=(
        key(), FieldProfile("espece", TEXT, distinct=12, values=None),
        FieldProfile("hauteur", REAL, distinct=150, minimum=1.5, maximum=32.0),
        FieldProfile("constante", REAL, distinct=1, minimum=4.0, maximum=4.0),
        FieldProfile("remarquable", BOOLEAN, distinct=2, values=(False, True))))
    found = propose(ProjectProfile(layers=(layer,)))
    assert [p.kind for p in found.proposals] == [profile.EXPLORE]
    rows = found.proposals[0].rows
    assert [(row["kind"], row["field"]) for row in rows] == [("stat", ""), ("chart", "espece"), ("range", "hauteur")]
    assert found.proposals[0].reason == "Arbres: number of features, chart of espece, range of hauteur."
    survives_the_model(found.proposals[0])
    small = LayerProfile("small", "Petite", POINT, 10, AREA, fields=(
        FieldProfile("classe", TEXT, distinct=3, values=("a", "b", "c")),))
    two = ProjectProfile(layers=(layer, small))
    assert propose(two).proposals[0].title == "Explore Arbres"
    assert propose(two, current_layer_id="small").proposals[0].title == "Explore Petite"


def test_nothing_to_propose_gives_a_reason_and_no_error():
    for project in (ProjectProfile(), ProjectProfile(layers=(LayerProfile("t", "Table", NONE, 10),)),
                    ProjectProfile(layers=(LayerProfile("p", "Points", POINT, None, None, fields=(
                        key(), FieldProfile("note", TEXT), FieldProfile("valeur", REAL, minimum=3, maximum=3))),))):
        found = propose(project)
        assert found.proposals == () and found.reason


def test_a_range_whose_bounds_round_to_one_number_is_not_proposed():
    layer = LayerProfile("l", "L", POINT, 50, AREA, fields=(
        FieldProfile("tiny", REAL, distinct=50, minimum=1e12, maximum=1e12 + 1e-3),
        FieldProfile("ok", REAL, distinct=20, minimum=0.0, maximum=1.0)))
    rows = propose(ProjectProfile(layers=(layer,))).proposals[0].rows
    assert [row["field"] for row in rows if row["kind"] == "range"] == ["ok"]


def test_the_auto_wish_reaches_a_model_that_knows_it(monkeypatch):
    proposal = replace(propose(fibre()).proposals[0], auto=True)
    made = model.make_module
    asked = []

    def make_module(modules, title, place="bottom", icon=model.DEFAULT_ICON, layout="rows", auto=False, **options):
        asked.append(auto)
        return made(modules, title, place, icon, layout, **options)

    monkeypatch.setattr(model, "make_module", make_module)
    to_module(proposal)
    assert asked == [True]


def test_a_panel_proposed_takes_no_id_of_a_panel_gone():
    made = to_module(propose(fibre()).proposals[0], [model.make_module([], "A")], retired=("m2",))
    assert made["id"] == "m3" and made["rows"] and all(row["id"].startswith("m3.w") for row in made["rows"])


def test_the_profile_imports_without_qgis_or_qt():
    core = Path(__file__).resolve().parents[4] / "core"
    result = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(core)!r}); "
                             f"sys.path.append({str(core.parent)!r}); "
                             "from modules import profile; assert 'qgis' not in sys.modules; "
                             "assert not [m for m in sys.modules if m.startswith(('PyQt', 'qgis'))]; "
                             "assert profile.propose(profile.ProjectProfile()).reason"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# --- the words of a proposal, for a caller that translates them, and what the agent reads of it --------------------

FRENCH = {profile.ZONES_TITLE: "Zones", profile.SHARED_TITLE: "Par {}", profile.EXPLORE_TITLE: "Explorer {}",
          profile.ZONES_NETWORK_REASON: "{} → {} couches du réseau.", profile.FEATURES: "Objets",
          profile.SHARED_REASON: "{} couches, chacune filtrée par son champ {}.",
          profile.EXPLORE_BOTH_REASON: "{} : nombre d'objets, graphique de {}, plage de {}."}


def test_each_proposal_carries_the_messages_of_its_title_and_reason():
    for proposal in propose(fibre()).proposals:
        message, *values = proposal.title_said
        assert message.format(*values)[:model.MAX_TITLE].rstrip() == proposal.title
        message, *values = proposal.reason_said
        assert message.format(*values) == proposal.reason


def test_a_proposal_in_other_words_keeps_its_rows_but_the_title_of_its_count():
    zones_panel, shared, explore = propose(fibre()).proposals
    worded = [profile.worded(p, lambda message: FRENCH.get(message, message)) for p in (zones_panel, shared, explore)]
    assert [p.title for p in worded] == ["Zones", "Par code_nro", "Explorer Bâtiments"]
    assert worded[0].reason == "NRO → SRO → ZAPBO → 4 couches du réseau."
    assert worded[2].reason == "Bâtiments : nombre d'objets, graphique de type, plage de nb_logements."
    assert worded[2].rows[0]["title"] == "Objets" and worded[2].rows[1:] == explore.rows[1:]
    assert worded[0].rows == zones_panel.rows and worded[1].rows == shared.rows
    assert to_module(worded[1])["title"] == "Par code_nro"


def test_a_translation_that_lost_a_value_falls_back_to_english():
    shared = propose(fibre()).proposals[1]
    assert profile.worded(shared, lambda message: "Par").title == "Par"  # no place for a value: said without it
    assert profile.worded(shared, lambda message: "{} {} {}").reason == shared.reason
    bare = replace(shared, title_said=(), reason_said=())
    assert profile.worded(bare, lambda message: "x") is bare


def test_the_rows_of_a_proposal_in_one_line_each():
    zones_panel, shared, explore = propose(fibre()).proposals
    assert profile.row_line(zones_panel.rows[0]) == "spatial: NRO → SRO, ZAPBO, Bâtiments (+3)"
    assert profile.row_line(shared.rows[0]) == "values: Bâtiments.code_nro"
    assert [profile.row_line(row) for row in explore.rows] == [
        "stat: Bâtiments count", "chart: Bâtiments.type", "range: Bâtiments.nb_logements"]


def test_the_layers_of_a_proposal_and_a_panel_already_there():
    zones_panel, shared, _explore = propose(fibre()).proposals
    assert profile.layers_of(zones_panel) == {"nro", "sro", "zapbo", "bati", "cables", "pbo", "cadastre"}
    assert profile.layers_of(shared) == {"bati", "cables", "pbo", "zapbo", "sro", "nro"}
    made = to_module(zones_panel)
    assert profile.already_there(zones_panel, [made]) and not profile.already_there(shared, [made])
    assert not profile.already_there(zones_panel, [])
