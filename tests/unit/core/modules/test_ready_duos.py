"""The duos « + » offers, read in the links of a project (core/modules/ready_duos.py): the project of the mockup of
16/12/2026, districts, their places, the visits of each place, trees nothing links, stops that bear a district name."""
from dataclasses import replace

import pytest

from core.modules import model, profile as p, ready_duos as ready
from core.modules.facets import Link

pytestmark = pytest.mark.unit
F, L = p.FieldProfile, p.LayerProfile
BOX = (0, 0, 1, 1)
NAMES = ("Bastide", "Centre", "Gare", "Jardins", "Lac", "Marché", "Port", "Remparts")


def few(*values):
    return dict(values=tuple(values), distinct=len(values))


DISTRICTS = L("q", "Quartiers", p.POLYGON, 8, BOX, key="id", fields=(
    F("id", p.INTEGER, technical=True, **few(*range(1, 9))), F("nom", p.TEXT, **few(*NAMES))))
PLACES = L("l", "Lieux", p.POINT, 300, BOX, fields=(
    F("id", p.INTEGER, technical=True, distinct=300, minimum=1, maximum=300),
    F("quartier_id", p.INTEGER, minimum=1, maximum=8, **few(*range(1, 9))), F("nom", p.TEXT, "Nom", distinct=300),
    F("type", p.TEXT, "Type", **few(*"abcdefgh")), F("note", p.REAL, "Note", distinct=15, minimum=0, maximum=5),
    F("ouvert", p.BOOLEAN, "Ouvert", **few(False, True)), F("maj", p.DATE, "Mise à jour", distinct=250)))
VISITS = L("v", "Visites", p.NONE, 1200, fields=(
    F("id", p.INTEGER, technical=True, distinct=1200, minimum=1, maximum=1200),
    F("lieu_id", p.INTEGER, distinct=290, minimum=1, maximum=300, technical=True),
    F("statut", p.TEXT, "Statut", **few("À faire", "À refaire", "Faite", "Refusée")),
    F("jour", p.DATE, "Jour", distinct=400)))
TREES = L("t", "Arbres", p.POINT, 5000, BOX, fields=(
    F("gid", p.INTEGER, technical=True, distinct=2000, capped=True), F("essence", p.TEXT, "Essence", **few(*"abcdefghijk")),
    F("hauteur", p.REAL, "Hauteur", distinct=100, minimum=1, maximum=30)))
STOPS = L("s", "Arrêts", p.POINT, 60, BOX, fields=(
    F("id", p.INTEGER, technical=True, distinct=60), F("nom", p.TEXT, "Nom", distinct=60),
    F("ligne", p.TEXT, "Ligne", **few("A", "B", "C", "D")), F("quartier", p.TEXT, "Quartier", **few("Centre", "Gare", "Port"))))
EVERY = p.ProjectProfile((DISTRICTS, PLACES, VISITS, TREES, STOPS))
LINKS = [Link("q", "id", "l", "quartier_id"), Link("l", "id", "v", "lieu_id")]
KEYS = dict(q="id", l="id", v="id", t="gid", s="id")
GUESS = Link("q", "nom", "s", "quartier")


def told(offer):
    return offer.kind, offer.named(), offer.reason(), [(duo.named(), *duo.said()) for duo in offer.duos]


def kinds(widgets):
    return [(widget["kind"], widget["layer"], widget.get("field", "")) for widget in widgets]


def test_the_project_of_the_mockup_gets_its_three_offers():
    family, near, guessed = ready.offers(EVERY, LINKS, keys=KEYS, current="l")
    assert told(family) == (ready.KEYS, "Lieux, in 3 duos", "Keys quartier_id, lieu_id", [
        ("Lieux", "Choice, figures", "Type, Ouvert"), ("Note", "Comparison", "Note, Mise à jour"),
        ("Visites", "Card", "Statut, results")])
    assert told(near) == (ready.NEAR, "Arbres around what is kept in Lieux", "No key: by the distance", [
        ("Arbres", "Figures", "Distance, Essence, Hauteur")])
    assert told(guessed)[:3] == (ready.GUESSED, "Arrêts", "Guessed link: quartier")
    assert guessed.links == (GUESS,) and not family.links and not near.links


def test_the_family_chooses_from_the_widest_layer_down_and_filters_below():
    places, quality, visits = ready.offers(EVERY, LINKS, keys=KEYS)[0].duos
    assert kinds(places.above) == [("pick", "q", "nom"), ("pick", "l", "nom"), ("stat", "l", ""), ("stat", "v", "")]
    assert [widget.get("key") for widget in places.above[:2]] == ["id", "id"]  # the fields the links follow
    assert kinds(places.below) == [("chart", "l", "type"), ("values", "l", "ouvert")]
    assert [(widget["aggregate"], widget["look"]) for widget in quality.above] == [("mean", "compare"),
                                                                                  ("per", "compare")]
    assert kinds(quality.below) == [("range", "l", "note"), ("period", "l", "maj")]
    assert kinds(visits.above) == [("record", "l", "nom")]
    assert visits.above[0]["related"] == dict(layer="v", fields=["jour", "statut"], title="Visites")
    assert kinds(visits.below) == [("chart", "v", "statut"), ("results", "l", "nom")]
    for duo in (places, quality, visits):  # short ones
        assert len(duo.above) <= 4 and len(duo.below) <= 2 and len(duo.named()) <= model.MAX_TITLE


def test_a_key_or_a_measure_of_the_shape_is_never_a_widget():
    shaped = L("l", "Lieux", p.POINT, 300, BOX, fields=PLACES.fields + (
        F("code_insee", p.INTEGER, **few(1, 2, 3, 4)), F("shape_area", p.REAL, distinct=300, minimum=1, maximum=9),
        F("x", p.REAL, distinct=300, minimum=1, maximum=9)))
    offer = ready.offers(p.ProjectProfile((DISTRICTS, shaped, VISITS)), LINKS, keys=KEYS)[0]
    fields = {widget.get("field") for duo in offer.duos for widget in duo.above + duo.below}
    assert not fields & {"quartier_id", "lieu_id", "id", "code_insee", "shape_area", "x"}


def test_the_field_the_map_is_coloured_by_comes_first_and_the_one_its_features_are_named_by():
    hints = {"l": ready.Hints(style="ouvert", label="nom")}
    places = ready.offers(EVERY, LINKS, hints, KEYS)[0].duos[0]
    assert kinds(places.below)[0] == ("chart", "l", "ouvert")


def test_by_the_distance_filters_from_every_feature_kept_and_leaves_them_as_they_are():
    around = ready.offers(EVERY, LINKS, keys=KEYS)[1].duos[0].below[0]
    assert (around["kind"], around["layer"], around["targets"], around["filter_source"]) == ("spatial", "l", ["t"], False)
    assert around["mode"] == "custom_selection" and around["expression"] == '"id" IS NOT NULL'
    assert around["settings"]["buffer_value"] == ready.NEAR_METRES
    from core.modules.spatial import is_display_expression
    assert not is_display_expression(around["expression"])  # « TRUE » chose nothing (QGIS 3.44, 18/12/2026)


def test_a_guessed_link_is_followed_only_once_confirmed():
    offer = ready.offers(EVERY, LINKS, keys=KEYS)[2]
    with_link, without = offer.made(confirmed=True)[0], offer.made()[0]
    assert kinds(with_link.above)[:2] == [("pick", "q", "nom"), ("pick", "s", "nom")]
    assert ("pick", "q", "nom") not in kinds(without.above) and kinds(without.above)[0] == ("pick", "s", "nom")
    assert kinds(with_link.below)[0] == ("chart", "s", "ligne")  # the district is chosen above


def test_the_field_of_a_link_followed_is_not_charted_under_the_list_that_chooses_by_it():
    more = L("s", "Arrêts", p.POINT, 60, BOX, fields=STOPS.fields[:3] + (F("quartier", p.TEXT, "Quartier", **few(*NAMES)),))
    offer = next(offer for offer in ready.offers(p.ProjectProfile((DISTRICTS, more)), keys=KEYS) if offer.links)
    assert kinds(offer.made(confirmed=True)[0].below)[0] == ("chart", "s", "ligne")
    assert kinds(offer.made()[0].below)[0] == ("chart", "s", "quartier")  # a field like the others without the link


def test_nor_under_the_card_of_the_layer_it_leads_to():
    """Seen from the districts, the stops they hold are not sorted by district again under the card of one district."""
    stops = L("s", "Arrêts", p.POINT, 60, BOX, fields=STOPS.fields[:2] + STOPS.fields[3:])  # no line: one category
    offer = next(offer for offer in ready.offers(p.ProjectProfile((DISTRICTS, stops)), keys=KEYS, current="q")
                 if offer.links)
    followed = [widget for duo in offer.made(confirmed=True) for widget in duo.above + duo.below]
    assert followed and ("chart", "s", "quartier") not in kinds(followed)
    assert all(duo.above and duo.below for duo in offer.made(confirmed=True) + offer.made())


def test_two_small_numbers_are_a_link_only_under_the_name_of_the_other_layer():
    sure, named = ready.guessed(EVERY.layers, [], KEYS)
    assert sure == [Link("q", "id", "l", "quartier_id"), GUESS]
    assert named == [Link("l", "id", "v", "lieu_id")]  # its values were not read: the adapter compares them
    assert ready.guessed(EVERY.layers, LINKS, KEYS)[0] == [GUESS]  # what the project declares is not guessed again
    other = L("x", "Parcs", p.POINT, 40, BOX, fields=(F("etat", p.INTEGER, **few(1, 2, 3)),))
    assert ready.guessed((DISTRICTS, other), [], KEYS) == ([], [])


def test_without_any_relation_the_whole_family_is_guessed_and_stays_to_confirm():
    sure, named = ready.guessed(EVERY.layers, [], KEYS)
    family, near, stops = ready.offers(EVERY, [], keys=KEYS, guesses=sure + named)
    assert told(family)[:3] == (ready.GUESSED, "Lieux, in 3 duos", "Guessed links: quartier_id, lieu_id")
    assert family.links == (Link("q", "id", "l", "quartier_id"), Link("l", "id", "v", "lieu_id"))
    assert [duo.named() for duo in family.made()] == ["Lieux", "Note", "Lieux: cards"]  # alone, unconfirmed
    assert not any(widget["layer"] != "l" for duo in family.made() for widget in duo.above + duo.below)
    assert near.kind == ready.NEAR and stops.links == (GUESS,)


def test_one_layer_alone_gets_its_own_duos():
    offer, = ready.offers(p.ProjectProfile((PLACES,)), keys=KEYS)
    assert told(offer) == (ready.ALONE, "Lieux", "No link with another layer", [
        ("Lieux", "Choice, figures", "Type, Ouvert"), ("Note", "Comparison", "Note, Mise à jour"),
        ("Lieux: cards", "Card", "Results")])
    assert ready.offers(p.ProjectProfile(())) == []
    bare = L("b", "Bare", p.POINT, 10, BOX, fields=(F("id", p.INTEGER, technical=True, distinct=10),))
    assert ready.offers(p.ProjectProfile((bare,)), keys=dict(b="id")) == []


def test_a_layer_whose_count_is_not_known_yet_still_gets_its_own_duos():
    """Read once the time was up, a layer has no count: it had its duos before the review of 18/12/2026, and keeps
    them; never the layers around it, whose distance its features tell."""
    late = L("l", "Lieux", p.POINT, None, BOX, fields=(F("nom", p.TEXT, "Nom"), F("type", p.TEXT, "Type")))
    offer, trees = ready.offers(p.ProjectProfile((late, replace(TREES, layer_id="t2", feature_count=None))),
                                keys=dict(l="id", t2="gid"), current="l")
    assert (offer.kind, offer.named(), trees.kind, trees.named()) == (ready.ALONE, "Lieux", ready.ALONE, "Arbres")
    assert kinds(offer.duos[0].above + offer.duos[0].below) == [("record", "l", "nom"), ("results", "l", "nom")]


def test_one_offer_by_the_distance_at_most_the_others_are_around_what_is_chosen_in_them():
    """Reviewed on 18/12/2026: three layers no key links made three offers by the distance, and left no room for the
    layers around a choice."""
    benches = L("b", "Bancs", p.POINT, 400, BOX, fields=(
        F("gid", p.INTEGER, technical=True, distinct=400), F("matiere", p.TEXT, "Matière", **few(*"abcd")),
        F("age", p.REAL, "Age", distinct=100, minimum=1, maximum=30)))
    lamps = L("m", "Lampes", p.POINT, 400, BOX, fields=(
        F("gid", p.INTEGER, technical=True, distinct=400), F("puissance", p.TEXT, "Puissance", **few(*"abcd"))))
    found = ready.offers(p.ProjectProfile((DISTRICTS, PLACES, TREES, benches, lamps)), LINKS[:1],
                         keys=dict(KEYS, b="gid", m="gid"), current="l")
    assert [(offer.kind, offer.named()) for offer in found] == [
        (ready.KEYS, "Lieux, in 3 duos"), (ready.NEAR, "Arbres around what is kept in Lieux"),
        (ready.AROUND, "Bancs and the layers around")]


def test_a_layer_of_a_web_service_or_protected_from_the_agent_is_left_out():
    project = p.ProjectProfile((DISTRICTS, replace(PLACES, remote=True), VISITS, replace(TREES, protected=True)))
    assert not any(widget["layer"] in ("l", "t") for offer in ready.offers(project, LINKS, keys=KEYS)
                   for duo in offer.duos for widget in duo.above + duo.below)


def _made(duos):
    """The rows these duos leave in the project, as the store keeps them."""
    return [dict(rows=[dict(kind=widget["kind"], layer_id=widget["layer"], field=widget.get("field", ""))
                       for widget in half]) for duo in duos for half in (duo.above, duo.below)]


def test_a_duo_already_there_is_not_offered_again_nor_its_links_from_the_other_end():
    family = ready.offers(EVERY, LINKS, keys=KEYS)[0]
    after = ready.offers(EVERY, LINKS, keys=KEYS, modules=_made(family.duos))
    assert [offer.kind for offer in after] == [ready.NEAR, ready.GUESSED]
    part = ready.offers(EVERY, LINKS, keys=KEYS, modules=_made(family.duos[:1]))[0]
    assert told(part)[1] == "Lieux, in 2 duos" and [duo.named() for duo in part.duos] == ["Note", "Visites"]
    everything = _made([duo for offer in ready.offers(EVERY, LINKS, keys=KEYS) for duo in offer.made(True)])
    assert ready.offers(EVERY, LINKS, keys=KEYS, modules=everything) == []  # nothing is made up for a layer in use


def test_no_more_duos_than_the_project_has_room_for():
    full = [dict(rows=[])] * (model.MAX_MODULES - 2)
    assert [len(offer.duos) for offer in ready.offers(EVERY, LINKS, keys=KEYS, modules=full)] == [1, 1]
    assert ready.offers(EVERY, LINKS, keys=KEYS, modules=[dict(rows=[])] * model.MAX_MODULES) == []
    # What there is no room for takes the place of no other offer: the family has three duos
    assert [offer.links for offer in ready.offers(EVERY, LINKS, keys=KEYS, modules=full, limit=1)] == [(GUESS,)]


def test_the_words_go_through_the_translation_of_the_caller():
    french = {"{}, in {} duos": "{}, en {} duos", "Keys {}": "Clés {}", "choice": "choix", "figures": "chiffres",
              "{} (average)": "{} (moyenne)"}
    offer = ready.offers(EVERY, LINKS, keys=KEYS)[0]
    assert (offer.named(lambda text: french.get(text, text)), offer.reason(lambda text: french.get(text, text))) == (
        "Lieux, en 3 duos", "Clés quartier_id, lieu_id")
    assert offer.duos[0].said(lambda text: french.get(text, text)) == ("Choix, chiffres", "Type, Ouvert")
    assert ready.said(offer.duos[1].above[0]["title"], lambda text: french.get(text, text)) == "Note (moyenne)"



def test_filtering_stands_for_the_lower_panel_of_a_duo_around_and_for_no_other():
    """« Above FILTERING », the form of « + » asked on 20/12/2026: the upper panel alone, FILTERING set to what the
    lower one would have filtered. Only where it does the same thing: the layers around what is chosen, by a
    distance. A key followed, or a layer filtered around another one, is not FILTERING's."""
    benches = L("b", "Bancs", p.POINT, 400, BOX, fields=(
        F("gid", p.INTEGER, technical=True, distinct=400), F("matiere", p.TEXT, "Matière", **few(*"abcd")),
        F("age", p.REAL, "Age", distinct=100, minimum=1, maximum=30)))
    lamps = L("m", "Lampes", p.POINT, 400, BOX, fields=(
        F("gid", p.INTEGER, technical=True, distinct=400), F("puissance", p.TEXT, "Puissance", **few(*"abcd"))))
    family, near, around = ready.offers(p.ProjectProfile((DISTRICTS, PLACES, TREES, benches, lamps)), LINKS[:1],
                                        keys=dict(KEYS, b="gid", m="gid"), current="l")
    assert around.kind == ready.AROUND
    spatial = next(widget for widget in around.duos[0].below if widget["kind"] == "spatial")
    native = ready.native_filter(around.duos[0])
    assert native == dict(layer="b", targets=[], predicates=["Intersect"],
                          metres=spatial["settings"]["buffer_value"])
    # No layer to filter is ticked for the user (decided on 20/12/2026): FILTERING keeps those it has
    assert spatial["targets"] == [] and native["metres"] > 0
    named = ready.Duo(("B",), around.duos[0].above, (dict(spatial, targets=["m"]),))
    assert ready.native_filter(named)["targets"] == ["m"]  # a duo that names its layers still says them
    assert all(ready.native_filter(duo) is None for duo in (*family.duos, *near.duos))
    assert ready.ABOVE in ready.FORMS


def test_the_count_of_panels_follows_the_form():
    """The button of the page says how many panels Add makes (C5 of the audit of 21/12/2026), read in the duos alone:
    two for a duo, the same two apart, one for a single panel, one above FILTERING for a duo it can stand for."""
    family, near, guessed = ready.offers(EVERY, LINKS, keys=KEYS, current="l")
    assert [ready.panel_count(family.duos, form) for form in (ready.DUO, ready.APART, ready.SINGLE, ready.ABOVE)] == [
        6, 6, 3, 6]  # a key followed: FILTERING cannot stand for it, each is a duo
    around = ready.Duo(("B",), ({"kind": "pick", "layer": "b"},),
                       ({"kind": "spatial", "layer": "b", "targets": [], "settings": {}},))
    assert ready.panel_count((around, *near.duos), ready.ABOVE) == 3
    assert ready.panel_count((around,), "whatever") == 2 and ready.panel_count((), ready.DUO) == 0
    # A8 of 23/12/2026: the dashboard makes the single panels, one for each duo, then puts them on the page of the window
    assert ready.panel_count(family.duos, ready.DASHBOARD) == ready.panel_count(family.duos, ready.SINGLE) == 3
    assert ready.DASHBOARD in ready.FORMS


# --- the fields each widget is made for (``fits``, 26/12/2026) -----------------------------------------------------


def test_the_fields_worth_a_widget_are_those_the_duos_take():
    """What « + » puts in the duos of Lieux: a list by the name, bars of the type, boxes of « ouvert », a range of the
    note, a period of the update; never the keys. Told by what they hold, the categories with their count of values."""
    assert ready.fits(PLACES) == dict(name="nom", categories={"type": 8, "ouvert": 2}, numbers=["note"], dates=["maj"])
    made = [widget for duo in ready.offers(p.ProjectProfile((PLACES,)), keys=dict(l="id"))[0].duos
            for widget in duo.above + duo.below]
    taken = {kind: [widget.get("field") for widget in made if widget["kind"] == kind]
             for kind in ("chart", "values", "range", "period")}
    found = ready.fits(PLACES)
    assert list(found["categories"])[0] in taken["chart"] and "ouvert" in taken["values"]
    assert found["numbers"][0] in taken["range"] and found["dates"][0] in taken["period"]


def test_the_field_the_map_is_coloured_by_comes_first_among_the_categories():
    assert list(ready.fits(PLACES, ready.Hints(style="ouvert"))["categories"]) == ["ouvert", "type"]


def test_a_code_a_coordinate_and_a_field_worth_nothing_are_worth_no_widget():
    layer = L("c", "Communes", p.POLYGON, 400, BOX, fields=(
        F("fid", p.INTEGER, technical=True, distinct=400, minimum=1, maximum=400),
        F("nom", p.TEXT, distinct=400), F("code_insee", p.INTEGER, distinct=400, minimum=31001, maximum=31999),
        F("x", p.REAL, distinct=400, minimum=0, maximum=9), F("population", p.INTEGER, distinct=390, minimum=12, maximum=9e5),
        F("photo", p.TEXT, distinct=3, null_share=0.97, values=("a", "b", "c")),
        F("pays", p.TEXT, **few("France"))))
    assert ready.fits(layer) == dict(name="nom", numbers=["population"])


def test_a_surface_typed_in_is_a_number_named_after_the_others():
    """Review of 26/12/2026: « surface » and « longueur » were left out by their name, as what a GIS writes of the
    shape: a farmed surface typed in is what its user filters by. A coordinate is still worth nothing."""
    layer = L("p", "Parcelles", p.POLYGON, 300, BOX, fields=(
        F("nom", p.TEXT, distinct=300), F("surface", p.REAL, distinct=280, minimum=0.1, maximum=42.0),
        F("rendement", p.REAL, distinct=120, minimum=1, maximum=9), F("lat", p.REAL, distinct=300, minimum=43, maximum=44)))
    assert ready.fits(layer)["numbers"] == ["rendement", "surface"]


def test_a_name_several_features_share_is_still_what_they_are_known_by():
    """Review of 26/12/2026: 300 street names for 1 000 segments gave no name, and « find a street » was said to be
    impossible, where a list to choose from takes the field."""
    streets = L("r", "Rues", p.LINE, 1000, BOX, fields=(
        F("fid", p.INTEGER, technical=True, distinct=1000, minimum=1, maximum=1000),
        F("nom_voie", p.TEXT, distinct=300), F("sens", p.TEXT, **few("double", "unique"))))
    assert ready.fits(streets) == dict(name="nom_voie", categories={"sens": 2},
                                       name_doubt="300 values for 1000 features: names repeat or are missing")
    shown = L("r", "Rues", p.LINE, 1000, BOX, fields=(F("voie", p.TEXT, distinct=300), F("sens", p.TEXT, **few("a", "b"))))
    assert "name" not in ready.fits(shown) and ready.fits(shown, ready.Hints(label="voie"))["name"] == "voie"


STATES = L("e", "États", p.NONE, 3, key="code", fields=(
    F("code", p.INTEGER, technical=True, **few(1, 2, 3)), F("libelle", p.TEXT, **few("Bon", "Moyen", "Mauvais"))))
BY_STATE = Link("e", "code", "l", "etat")


@pytest.mark.parametrize("held, below", [(F("etat", p.TEXT, **few("1", "2", "3")), "etat"),
                                         (F("etat", p.INTEGER, minimum=1, maximum=3, **few(1, 2, 3)), "ouvert")])
def test_a_table_of_codes_a_form_lists_takes_the_place_of_no_relation(held, below):
    """Review of 28/12/2026, n° 4: the states of the places, listed by a form, stood in the lead for their districts,
    and the text the form lists was offered no more."""
    places = replace(PLACES, fields=PLACES.fields + (held,))
    every, keys = p.ProjectProfile((DISTRICTS, places, VISITS, STATES)), dict(KEYS, e="code")
    before = ready.offers(every, LINKS, keys=keys, current="l", guesses=[])
    after = ready.offers(every, LINKS, keys=keys, current="l", guesses=[BY_STATE], stated={BY_STATE: "form"})
    assert told(after[0])[:3] == told(before[0])[:3] and not after[0].links
    assert [kinds(duo.above) for duo in after[0].duos] == [kinds(duo.above) for duo in before[0].duos]
    assert kinds(after[0].duos[0].above)[0] == ("pick", "q", "nom")
    # A number is the key of the other table (as with any link guessed): it is no more a list to tick
    assert kinds(before[0].duos[0].below) == [("chart", "l", "type"), ("values", "l", "etat")]
    assert kinds(after[0].duos[0].below) == [("chart", "l", "type"), ("values", "l", below)]
    alone = ready.offers(p.ProjectProfile((places, STATES)), keys=keys, guesses=[BY_STATE], stated={BY_STATE: "form"})
    assert (alone[0].kind, alone[0].links, alone[0].reason()) == (ready.GUESSED, (BY_STATE,), "Linked by a form: etat")
    assert ("pick", "e", "libelle") in kinds(alone[0].made(confirmed=True)[0].above)
    assert ("pick", "e", "libelle") not in kinds(alone[0].made()[0].above)


def test_an_offer_says_what_its_links_are_said_by():
    every = p.ProjectProfile((DISTRICTS, PLACES, VISITS))

    def reason(stated):
        return ready.offers(every, keys=KEYS, guesses=LINKS, stated=stated)[0].reason()
    assert reason(dict.fromkeys(LINKS, "form")) == "Linked by a form: quartier_id, lieu_id"
    assert reason(dict.fromkeys(LINKS, "join")) == "Linked by a join: quartier_id, lieu_id"
    for stated in (None, {}, {LINKS[0]: "form", LINKS[1]: "join"}):  # not the same for them both
        assert reason(stated) == "Guessed links: quartier_id, lieu_id"
    assert reason({LINKS[0]: "form"}) == "Linked by a form: quartier_id"  # by itself: the other is only guessed


def test_past_three_offers_a_link_a_form_says_takes_the_place_of_no_family():
    """« + » keeps one offer of each kind before a second family of relations: a form is no kind worth it. Nor is a
    guess then, which stood where what the form says did not (review of 29/12/2026, n° 9)."""
    every, found, keys = _families("Lots", "Voies", "Puits", "Ponts")

    def offered(links, **more):
        return [offer.kind for offer in ready.offers(every, links, keys=keys, **more)]
    assert offered(found[:3], guesses=[]) == [ready.KEYS] * 3
    assert offered(found[:3], guesses=found[3:]) == [ready.KEYS, ready.KEYS, ready.GUESSED]  # as before
    assert offered(found[:3], guesses=found[3:], stated={found[3]: "form"}) == [ready.KEYS] * 3
    # Two families: what the form says is the third, not what is only guessed
    for said, guess in (found[2:], found[:1:-1]):
        assert offered(found[:2], guesses=[said, guess], stated={said: "form"}) == [ready.KEYS, ready.KEYS, ready.GUESSED]
        assert ready.offers(every, found[:2], keys=keys, guesses=found[2:], stated={said: "form"})[2].links == (said,)


def test_asked_for_one_offer_what_a_form_says_comes_before_what_is_guessed():
    """Review of 29/12/2026, n° 9: asked for one offer about a layer its form links, the agent got a guess elsewhere."""
    every, found, keys = _families("Lots", "Voies")

    def offered(current, limit, **more):
        return [offer.links for offer in ready.offers(every, keys=keys, guesses=found, current=current, limit=limit, **more)]
    assert offered("c0", 1) == [(found[0],)] and offered("c1", 1) == [(found[1],)]
    for said in found:
        guess = next(link for link in found if link != said)
        assert offered(said.child, 1, stated={said: "form"}) == [(said,)]
        assert offered(said.child, 3, stated={said: "form"})[:2] == [(said,), (guess,)]
    assert offered("c1", 1, stated=dict.fromkeys(found, "form")) == [(found[1],)]


def test_the_offers_of_the_layer_the_user_named_come_first():
    """Third review of 29/12/2026, C: asked for a dashboard of a layer (``propose_panels``), the card had three about
    others, for a form was said elsewhere. What is said still comes before what is guessed on each side."""
    every, found, keys = _families("Lots", "Voies", "Puits", "Ponts")

    def offered(current, limit, said, **more):
        return [offer.links or offer.named() for offer in ready.offers(
            every, found[:2], keys=keys, guesses=found[2:], stated={said: "form"}, current=current, limit=limit, **more)]
    said, guess = found[2:]
    for limit in (1, 2, 3):
        told = offered("c3", limit, said, named=True)
        assert told == [(guess,), "Lots", "Voies"][:limit]  # then the others, as they come without it
        assert (guess,) not in offered("c3", limit, said)  # the layer the user works on is no layer they named
    assert offered("c1", 3, said, named=True) == ["Voies", "Lots", (said,)]
    # Two offers of the layer named: what a form says of it, then what is guessed of it
    more = [*every.layers, L("x", "Essais", p.NONE, 300, fields=(
        F("puits", p.INTEGER, **few(*range(8))), F("ponts", p.INTEGER, **few(*range(8))), F("etat", p.TEXT, **few(*"abcd"))))]
    both = [Link("p3", "id", "x", "ponts"), Link("p2", "id", "x", "puits")]
    for first in both:
        two = ready.offers(p.ProjectProfile(tuple(more)), found[:2], keys=keys, guesses=both, stated={first: "form"},
                           current="x", named=True)
        assert two[0].links == (first,)


@pytest.mark.parametrize("name, kind", [
    ("l", ready.KEYS), ("q", ready.KEYS), ("v", ready.KEYS), ("s", ready.GUESSED), ("t", ready.NEAR)])
def test_one_offer_asked_of_a_layer_named_is_about_it(name, kind):
    offer, = ready.offers(EVERY, LINKS, keys=KEYS, current=name, named=True, limit=1)
    assert offer.kind == kind and name in ready.layers_of(offer.duos)


@pytest.mark.parametrize("links", [dict(links=LINKS), dict(guesses=[*LINKS, GUESS])])
def test_an_offer_whose_links_alone_are_of_the_layer_named_is_about_it(links):
    """The panels show the duo of the districts already: those left are about the places and their visits, followed from
    the districts all the same."""
    family = ready.offers(EVERY, LINKS, keys=KEYS)[0]
    offer, = ready.offers(EVERY, keys=KEYS, modules=_made(family.duos[:1]), current="q", named=True, limit=1, **links)
    assert offer.named() == "Lieux, in 2 duos" and "q" not in ready.layers_of(offer.duos)


def test_the_places_are_never_full_for_the_layer_named():
    """What no key links is looked at while there is a place left: a family took the only one."""
    every, found, keys = _families("Lots")
    lone = replace(STOPS, fields=STOPS.fields[:3])  # without the name of its district

    def offered(layers, links, **more):
        return [(offer.kind, offer.duos[0].above[0]["layer"]) for offer in ready.offers(
            p.ProjectProfile((*layers, *every.layers)), [*links, *found], keys=dict(KEYS, **keys), named=True, **more)]
    assert offered((TREES, lone), (), current="s", limit=1) == [(ready.AROUND, "s")]
    # The trees around the places speak of the places too: before another family
    named = offered((DISTRICTS, PLACES, TREES), LINKS[:1], current="l", limit=2)
    assert [kind for kind, _layer in named] == [ready.KEYS, ready.NEAR]


@pytest.mark.parametrize("said", [False, True])
@pytest.mark.parametrize("limit", [1, 2, 3])
def test_an_offer_nothing_is_made_of_takes_the_place_of_no_other(limit, said):
    """Third review of 29/12/2026, B: a table of codes without a name, and the readings of its sensors: without its
    link there is nothing to make. The card of the agent leaves it out, and said « No dashboard to offer »."""
    every, found, keys = _families("Trees")
    codes, layers, bare = tuple(f"K{rank}" for rank in range(8)), [], []
    for rank in range(limit):
        layers += [L(f"s{rank}", f"Sensors {rank}", p.NONE, 8, fields=(F("code", p.TEXT, technical=True, **few(*codes)),)),
                   L(f"r{rank}", f"Readings {rank}", p.NONE, 300, fields=(
                       F("sensor", p.TEXT, technical=True, **few(*codes)), F("day", p.DATE, distinct=300)))]
        bare.append(Link(f"s{rank}", "code", f"r{rank}", "sensor"))

    def offered(**more):
        return ready.offers(p.ProjectProfile((*layers, *every.layers)), keys=keys, guesses=[*bare, *found], limit=limit,
                            stated=dict.fromkeys(bare, "form") if said else None, **more)
    assert said is False or [offer.made() for offer in offered()] == [()] * limit  # « + », where a click confirms them
    offers = offered(unconfirmed=False)
    assert [offer.links for offer in offers] == [tuple(found)] and offers[0].made()
    # With nothing else in the project, what each layer has by itself is offered: nothing speaks of it yet
    alone = ready.offers(p.ProjectProfile(tuple(layers)), guesses=bare, unconfirmed=False, limit=limit)
    assert alone and all(offer.kind == ready.ALONE and offer.made() for offer in alone)


CODES = tuple(f"K{rank}" for rank in range(8))
SENSORS = L("k", "Sensors", p.POINT, 8, BOX, fields=(F("code", p.TEXT, technical=True, **few(*CODES)),))  # nothing to choose
READINGS = L("r", "Readings", p.NONE, 300, fields=(
    F("sensor", p.TEXT, technical=True, **few(*CODES)), F("day", p.DATE, distinct=300)))
LAMPS = L("m", "Lamps", p.POINT, 30000, BOX, fields=(  # more than MOST_AROUND: no offer turns around them
    F("gid", p.INTEGER, technical=True, distinct=2000, capped=True), F("power", p.TEXT, **few(*"abcd"))))
BY_SENSOR = Link("k", "code", "r", "sensor")


def test_what_is_around_an_offer_left_out_is_still_offered():
    """Fourth review of 29/12/2026, n° 2: the sensors left out, for nothing is made of them before their link is
    confirmed, « Lamps around what is kept in Sensors » went with them."""
    every, found, keys = _families("Trees")

    def offered(*layers, links=(), modules=(), **more):
        return [(offer.kind, offer.named()) for offer in ready.offers(
            p.ProjectProfile(layers), keys=dict(keys, k="code", m="gid"), guesses=[BY_SENSOR, *links], modules=modules,
            stated={BY_SENSOR: "form"}, unconfirmed=False, **more)]
    near = (ready.NEAR, "Lamps around what is kept in Sensors")
    assert near in offered(SENSORS, READINGS, LAMPS, *every.layers, links=found)
    for name in ("k", "m"):
        assert offered(SENSORS, READINGS, LAMPS, *every.layers, links=found, current=name, named=True, limit=1) == [near]
    # The panels choose in the lamps and in the readings already: nothing was left
    modules = [dict(rows=[dict(kind="values", layer_id="m", field="power")]),
               dict(rows=[dict(kind="period", layer_id="r", field="day")])]
    assert offered(SENSORS, READINGS, LAMPS, modules=modules) == [near]
    # Its layers stay to offer by themselves: a table of codes, and readings that are points
    points = replace(READINGS, geometry=p.POINT, extent=BOX, fields=READINGS.fields + (F("type", p.TEXT, **few(*"abcd")),))
    assert (ready.AROUND, "Readings and the layers around") in offered(replace(SENSORS, geometry=p.NONE), points, LAMPS)


def test_a_layer_named_that_no_offer_speaks_of_is_offered_by_itself():
    """Fourth review of 29/12/2026, n° 3: asked for a dashboard of a table nothing links, the card had those of others,
    where the same table alone in its project has its own."""
    every, found, keys = _families("Trees")
    budget = L("b", "Budget", p.NONE, 300, fields=(F("chapter", p.TEXT, **few(*"abcd")), F("amount", p.REAL, distinct=200)))
    bare = L("x", "Bare", p.NONE, 10, fields=(F("id", p.INTEGER, technical=True, distinct=10),))
    one = L("o", "One", p.NONE, 1, fields=(F("day", p.DATE, distinct=1),))
    project = p.ProjectProfile((budget, bare, one, *every.layers))

    def offered(current, modules=(), **more):
        return [(offer.kind, offer.named(), offer.reason()) for offer in ready.offers(
            project, found, keys=keys, current=current, modules=modules, **more)]
    trees, own = (ready.KEYS, "Trees", "Key zone"), (ready.ALONE, "Budget", "No link with another layer")
    assert offered("b", named=True) == [own, trees] and offered("b", named=True, limit=1) == [own]
    assert offered("b") == [trees]  # the layer the user works on is no layer they named
    assert offered("c0", named=True) == [trees]  # it has its own
    assert offered("x", named=True) == offered("o", named=True) == [trees]  # no field to choose by, or one feature
    assert offered("gone", named=True) == [trees]  # a raster, a web service
    chosen = [dict(rows=[dict(kind="values", layer_id="b", field="chapter")])]
    assert offered("b", chosen, named=True) == [trees]  # a panel chooses in it already


@pytest.mark.parametrize("field", [READINGS.fields[1], F("type", p.TEXT, **few(*"abcd"))])  # the sensors make a duo, or none
def test_an_offer_of_one_layer_does_not_say_that_nothing_links_it(field):
    """« No link with another layer » was said of readings a form links to their sensors: that link waits for a click."""
    every, found, keys = _families("Trees")
    readings = replace(READINGS, fields=(READINGS.fields[0], field))

    def reason(*layers, stated="", declared=(), **more):
        offer = ready.offers(p.ProjectProfile((SENSORS, readings, *layers)), [*found, *declared], keys=dict(keys, k="code"),
                             guesses=[] if declared else [BY_SENSOR], stated={BY_SENSOR: stated}, current="r",
                             unconfirmed=False, **more)[0]
        assert offer.kind == ready.ALONE and offer.named() == "Readings" and offer.made() and not offer.links
        return offer.reason()
    for layers, more in (((), {}), (every.layers, dict(named=True))):  # nothing else to offer, or a layer named
        assert reason(*layers, stated="form", **more) == "Linked by a form: sensor"
        assert reason(*layers, stated="join", **more) == "Linked by a join: sensor"
        assert reason(*layers, **more) == "Guessed link: sensor"
        if field.kind == p.TEXT:  # a key of the project that makes no duo
            assert reason(*layers, declared=[BY_SENSOR], **more) == "Key sensor"


def _families(*names):
    """(a project of a list of codes and a table that holds them for each of ``names``, their links, the keys)."""
    layers, found, keys = [], [], {}
    for rank, name in enumerate(names):
        parent, child = f"p{rank}", f"c{rank}"
        layers += [L(parent, f"Zone {name}", p.NONE, 8, key="id", fields=(
            F("id", p.INTEGER, technical=True, **few(*range(8))), F("nom", p.TEXT, **few(*NAMES)))),
            L(child, name, p.NONE, 300, fields=(F("zone", p.INTEGER, **few(*range(8))), F("type", p.TEXT, **few(*"abcd"))))]
        found.append(Link(parent, "id", child, "zone"))
        keys[parent] = "id"
    return p.ProjectProfile(tuple(layers)), found, keys


def test_the_field_a_form_lists_the_features_by_names_them_before_the_one_qgis_shows():
    """28/12/2026: « Value relation » says which text names a feature of the other table; QGIS guesses it."""
    towns = L("c", "Communes", p.POLYGON, 400, BOX, fields=(
        F("name_of_the_mayor", p.TEXT, distinct=400), F("libelle", p.TEXT, distinct=390), F("canton", p.TEXT, distinct=30)))
    shown = ready.Hints(label="name_of_the_mayor")
    assert ready.fits(towns, shown)["name"] == "name_of_the_mayor"
    assert ready.fits(towns, ready.Hints(label="name_of_the_mayor", form="libelle"))["name"] == "libelle"
    # One a few features share, a number, a field that is gone: as without it
    for form in ("canton", "id", "parti"):
        assert ready.fits(towns, ready.Hints(label="name_of_the_mayor", form=form)) == ready.fits(towns, shown)
    streets = L("r", "Rues", p.LINE, 1000, BOX, fields=(F("voie", p.TEXT, distinct=300), F("tenant", p.TEXT, distinct=310)))
    assert ready.fits(streets, ready.Hints(label="voie", form="tenant"))["name"] == "tenant"


def test_no_more_than_the_best_fields_of_each_and_nothing_of_a_layer_not_read():
    many = L("m", "Mesures", p.POINT, 900, BOX, fields=tuple(
        F(f"n{rank}", p.REAL, distinct=100 + rank, minimum=0, maximum=9) for rank in range(7)))
    assert ready.fits(many) == dict(numbers=["n6", "n5", "n4", "n3"])  # the most values first
    unread = L("w", "Flux", p.POINT, None, BOX, remote=True, fields=(F("gml_id", p.TEXT, technical=True), F("etat", p.TEXT)))
    assert ready.fits(unread) == {}


def test_a_field_of_categories_names_nothing_and_a_row_number_of_an_export_measures_nothing():
    """Review of 26/12/2026: « libre » (yes/no) and « type_economie » were told as the name of the features, and
    OBJECTID_1 stood before the surface."""
    own = L("p", "Parcelles", p.POLYGON, 500, (0, 0, 1, 1), fields=(
        F("libre", p.TEXT, **few("oui", "non")),
        F("OBJECTID_1", p.INTEGER, minimum=1, maximum=500, distinct=500),
        F("Shape_Area", p.REAL, minimum=1.0, maximum=9.0, distinct=400)))
    found = ready.fits(own)
    assert "name" not in found
    assert found["numbers"] == ["Shape_Area"]


@pytest.mark.parametrize("name, code", [
    ("code_insee", True), ("insee", True), ("CP", True), ("siret", True), ("postal", True), ("pop_code", True), ("nb_id", True),
    # review of 27/12/2026: a measure comes first in its name
    ("pop_insee", False), ("population_insee", False), ("revenu_insee", False), ("nb_codes_postaux", False), ("nb_siret", False),
    ("population", False), ("surface", False), ("insee_pop", False), ("med_insee", False), ("menages_insee", False),
    ("tx_insee", False), ("geocode_score", False), ("area_codes", True), ("code_surface", True)])
def test_a_measure_whose_name_holds_a_code_is_no_code(name, code):
    assert ready.is_code(name) is code
