"""The duos « + » and the agent offer for a project without any link (core/modules/ready_duos.py, 18/12/2026): an
extract of OpenStreetMap as Simon opened La Valette, its layers read as ``adapters/modules/project_profile.py`` reads
them. Above, what is chosen; below, the other layers within a distance of it, as FILTERING filters.

Every layer has ``fid`` and ``osm_id`` (unique), ``osm_type`` (node, way, relation), ``other_tags`` (keys and values),
``google_search`` (an address of Google Maps). The amenities have a name for 95 % of them and ten kinds; the places of
tourism a photo for 2 % of them; the parkings one point.
"""
import pytest

from core.modules import profile as p, ready_duos as ready

pytestmark = pytest.mark.unit
F, L = p.FieldProfile, p.LayerProfile
BOX = (14.50, 35.89, 14.52, 35.90)
AMENITIES = ("restaurant", "cafe", "bar", "place_of_worship", "fast_food", "toilets", "ice_cream", "pub", "bank",
             "pharmacy")


def osm(count, *own, kinds=2):
    """The fields GDAL writes of OpenStreetMap, around those of the layer."""
    return (F("fid", p.INTEGER, technical=True, distinct=count, minimum=1, maximum=count),
            F("osm_id", p.TEXT, technical=True, distinct=count),
            F("osm_type", p.TEXT, distinct=kinds, values=("node", "relation", "way")[:kinds]),
            *own,
            F("other_tags", p.TEXT, technical=True, distinct=count // 2, null_share=0.1),
            F("google_search", p.TEXT, "Lien Google Maps", distinct=count, link=True, null_share=0.0))


AMENITY = L("a", "Aménités", p.POINT, 272, BOX, key="fid", span=(1150.0, 1063.0), fields=osm(
    272, F("name", p.TEXT, "Nom", distinct=256, null_share=13 / 272),
    F("amenity", p.TEXT, "Type", distinct=10, values=AMENITIES, null_share=0.0),
    F("photo", p.TEXT, distinct=0, null_share=1.0), F("horaires", p.TEXT, distinct=0, null_share=1.0)))
TOURISM = L("t", "Tourisme et monuments", p.POINT, 236, BOX, key="fid", span=(1640.0, 1085.0), fields=osm(
    236, F("name", p.TEXT, distinct=136, null_share=99 / 236),
    F("tourism", p.TEXT, "Type touristique", distinct=10, null_share=124 / 236,
      values=(None, "artwork", "attraction", "gallery", "guest_house", "hostel", "hotel", "information", "museum",
              "viewpoint", "yes")),
    F("photo", p.TEXT, "Photo de couverture", distinct=7, link=True, null_share=229 / 236), kinds=3))
PARKING = L("pp", "Parkings (points)", p.POINT, 1, BOX, key="fid", span=(0.0, 0.0), fields=(
    F("fid", p.INTEGER, technical=True, distinct=1, minimum=1, maximum=1),
    F("osm_id", p.TEXT, technical=True, distinct=1), F("osm_type", p.TEXT, distinct=1, values=("node",)),
    F("name", p.TEXT, distinct=0, null_share=1.0), F("amenity", p.TEXT, distinct=1, values=("parking",))))
ROADS = L("r", "Routes", p.LINE, 816, BOX, key="fid", span=(1849.0, 1728.0), fields=osm(
    816, F("name", p.TEXT, distinct=92, null_share=456 / 816), F("highway", p.TEXT, distinct=13, null_share=0.0),
    kinds=1))
CASH = L("c", "ATM", p.POINT, 10, BOX, key="fid", span=(1015.0, 749.0), fields=osm(
    10, F("amenity", p.TEXT, distinct=1, values=("atm",)), kinds=1))
LA_VALETTE = p.ProjectProfile((PARKING, AMENITY, TOURISM, ROADS, CASH))
KEYS = {layer.layer_id: "fid" for layer in LA_VALETTE.layers}
NAMED = {layer.layer_id: ready.Hints(label="name") for layer in LA_VALETTE.layers}  # QGIS shows a feature by its name


def offers(**options):
    return ready.offers(LA_VALETTE, hints=NAMED, keys=KEYS, current="pp", **options)


def widgets(offer):
    return [widget for duo in offer.duos for widget in duo.above + duo.below]


def test_a_field_worth_nothing_says_why():
    flaws = p.flaws(AMENITY)
    assert flaws == {"fid": p.TECHNICAL, "osm_id": p.TECHNICAL, "osm_type": p.TECHNICAL, "other_tags": p.TECHNICAL,
                     "google_search": p.LINK, "photo": p.EMPTY, "horaires": p.EMPTY}
    assert p.flaws(TOURISM)["photo"] == p.EMPTY  # 2 % of the features have one: an address does not save it
    # One feature: each field has one value or none there, which says nothing of the field
    assert p.flaws(PARKING) == {"fid": p.TECHNICAL, "osm_id": p.TECHNICAL, "osm_type": p.TECHNICAL}
    assert p.flaws(CASH)["amenity"] == p.CONSTANT
    # The rule is no list of names: osm_type is a field of three values beside an identifier of each feature
    assert p.flaw(F("osm_type", p.TEXT, distinct=3)) == ""
    places = L("l", "Lieux", p.POINT, 300, fields=(F("lieu_id", p.INTEGER, technical=True, distinct=40),
                                                   F("lieu_type", p.TEXT, distinct=3)))
    assert p.flaws(places) == {"lieu_id": p.TECHNICAL}  # the key of another layer, repeated: its kind is a field


def test_one_value_or_none_is_told_of_a_layer_read_whole_only():
    """A filter, or one feature, leaves each field one value or none: a card on the commune chosen stays possible."""
    commune = L("co", "Commune", p.POLYGON, 1, fields=(F("nom", p.TEXT, distinct=1, null_share=0.0),
                                                       F("population", p.INTEGER, distinct=1, null_share=0.0),
                                                       F("site_web", p.TEXT, distinct=1, link=True, null_share=0.0)))
    assert p.flaws(commune) == {"site_web": p.LINK}  # a web address is one whatever the filter
    left = L("t", "Tourisme", p.POINT, 40, filtered=True, fields=(F("tourism", p.TEXT, distinct=1, null_share=0.0),
                                                                    F("photo", p.TEXT, distinct=0, null_share=1.0),
                                                                    F("fid", p.INTEGER, technical=True, distinct=40)))
    assert p.flaws(left) == {"fid": p.TECHNICAL}
    assert p.flaws(L("t", "Tourisme", p.POINT, 40, fields=left.fields)) == {
        "fid": p.TECHNICAL, "tourism": p.CONSTANT, "photo": p.EMPTY}


def test_a_field_of_one_value_and_many_without_is_a_yes_or_no():
    shops = L("s", "Shops", p.POINT, 200, fields=(F("wheelchair", p.TEXT, distinct=1, null_share=0.5),
                                                  F("country", p.TEXT, distinct=1, null_share=0.02)))
    assert p.flaws(shops) == {"country": p.CONSTANT}


def test_a_field_beside_an_identifier_of_a_software_only_is_technical():
    """osm_type tells the kind of osm_id; building_use is a field of the building that building_id numbers."""
    count = 500
    buildings = L("b", "Buildings", p.POLYGON, count, fields=(
        F("building_id", p.INTEGER, technical=True, distinct=count),
        F("building_use", p.TEXT, distinct=3, values=("house", "office", "shop"), null_share=0.0),
        F("building_levels", p.INTEGER, distinct=3, minimum=1, maximum=3, null_share=0.0),
        F("osm_id", p.TEXT, technical=True, distinct=count),
        F("osm_type", p.TEXT, distinct=2, values=("node", "way"), null_share=0.0),
        F("@id", p.TEXT, technical=True, distinct=count),
        F("@type", p.TEXT, distinct=2, values=("node", "way"), null_share=0.0)))
    assert p.flaws(buildings) == {"building_id": p.TECHNICAL, "osm_id": p.TECHNICAL, "osm_type": p.TECHNICAL,
                                  "@id": p.TECHNICAL, "@type": p.TECHNICAL}


@pytest.mark.parametrize("value, link, blob", [
    ("https://www.google.com/maps/search/?api=1&query=222%20Wine%20Bar", True, False),
    ("www.heritagemalta.mt", True, False), ("http://a.b/c d", False, False), ("Wine bar", False, False),
    ('"check_date"=>"2025-10-16","cuisine"=>"pizza"', False, True), ('"note"=>NULL', False, True),
    ('{"cuisine": "pizza"}', False, True), ("[1, 2]", False, True), ("{not json}", False, False), (None, False, False),
])
def test_a_web_address_and_a_blob_of_keys_and_values(value, link, blob):
    assert (p.looks_like_link(value), p.looks_like_blob(value)) == (link, blob)


def test_most_of_the_texts_read_tell_the_kind_of_a_field():
    assert p.mostly(["https://a.org/1", "https://a.org/2", " ", None], p.looks_like_link)
    assert not p.mostly(["https://a.org/1", "Musée"], p.looks_like_link) and not p.mostly([None, ""], p.looks_like_link)


def test_the_richest_layer_first_never_the_one_of_one_feature():
    found = offers()
    # The places of tourism and the roads are filtered around the amenities: made with them, an offer around them
    # would filter the amenities, and each would replace what the other chose (the review of 18/12/2026)
    assert [(offer.kind, offer.named()) for offer in found] == [(ready.AROUND, "Aménités and the layers around")]
    assert not any(widget["layer"] == "pp" for offer in found for duo in offer.duos for widget in duo.above)
    assert all(len(offer.duos) == 1 for offer in found)


def test_above_its_category_to_click_its_names_and_the_card_of_one():
    duo = offers()[0].duos[0]
    assert [(widget["kind"], widget.get("field"), widget.get("shape")) for widget in duo.above] == [
        ("chart", "amenity", "bars"), ("results", "name", None), ("record", "name", None)]
    assert duo.above[2]["fields"] == ["amenity", "google_search"]  # the address in the card, as a link
    assert not any(widget["kind"] == "pick" for widget in duo.above)  # « All (272) ‹ › » would say the names twice
    assert ready.explained(duo)[0] == ("the values of Type to click; the names, a click chooses one; the card of the "
                                       "one chosen")


def test_below_the_other_layers_within_a_distance_of_what_is_chosen():
    duo = offers()[0].duos[0]
    around = duo.below[0]
    assert (around["kind"], around["layer"], around["mode"], around["filter_source"]) == (
        "spatial", "a", "custom_selection", False)
    assert around["expression"] == '"fid" IS NOT NULL'  # every feature the choice above leaves
    # The three most useful others, those counted below: the parkings point is left as it is
    assert around["targets"] == ["t", "r", "c"]
    # One amenity each 67 m: twice that, 134 m, said 150 m, as Simon chose in FILTERING. AND: the filter another panel
    # or FILTERING set on a layer around stays (the review of 18/12/2026)
    assert around["settings"] == dict(geometric_predicates=["Intersect"], buffer_value=150.0,
                                      other_layers_combine_operator="AND")
    assert ready.said(around["title"]) == "Within 150 m" and offers()[0].reason() == (
        "No key: the other layers within 150 m")
    assert [(widget["kind"], widget["layer"], widget["card"]) for widget in duo.below[1:]] == [
        ("stat", "t", ready.FIGURES), ("stat", "r", ready.FIGURES), ("stat", "c", ready.FIGURES)]
    assert ready.explained(duo)[1] == ("the 3 other layers within 150 m of what is chosen above; how many features of "
                                       "Tourisme et monuments, Routes, ATM are left")


def test_no_field_worth_nothing_in_any_widget():
    for offer in offers():
        for widget in widgets(offer):
            fields = [widget.get("field", "")] + list(widget.get("fields", ()))
            assert not set(fields) & {"fid", "osm_id", "osm_type", "other_tags", "photo", "horaires"}, widget
            if widget["kind"] in ("chart", "results", "pick"):
                assert widget["field"] != "google_search"


def test_a_number_is_a_histogram_when_there_is_no_category():
    heights = L("h", "Arbres", p.POINT, 400, BOX, key="fid", span=(800.0, 800.0), fields=(
        F("fid", p.INTEGER, technical=True, distinct=400), F("hauteur", p.REAL, "Hauteur", distinct=120, minimum=2,
                                                            maximum=31)))
    duo = ready.offers(p.ProjectProfile((heights, ROADS)), keys=KEYS | {"h": "fid"}, current="h")[0].duos[0]
    assert [(widget["kind"], widget["field"], widget["shape"]) for widget in duo.above] == [
        ("chart", "hauteur", "histogram")]
    assert duo.below[0]["settings"]["buffer_value"] == 100.0  # one tree each 40 m


@pytest.mark.parametrize("span, metres", [(None, 50), ((0.0, 0.0), 50), ((1150.0, 1063.0), 150),
                                          ((20000.0, 9000.0), 2000), ((5e6, 5e6), 10000)])
def test_the_distance_follows_the_spacing_of_the_features(span, metres):
    from dataclasses import replace
    layer = replace(AMENITY, span=span)
    duo = ready.offers(p.ProjectProfile((layer, ROADS)), keys=KEYS, current="a")[0].duos[0]
    assert duo.below[0]["settings"]["buffer_value"] == float(metres)


def test_the_distance_is_public_and_the_offer_by_distance_keeps_its_names():
    """The band of a duo proposes the same distance as « + » (``near_metres``), and still makes the row « nearby » of
    ``NEAR_METRES`` with ``NAME_NEAR`` and ``NEARBY``."""
    assert ready.near_metres((1150.0, 1063.0), 272) == 150 and ready.near_metres((1150.0, 1063.0), 1) == 50
    assert ready.near_metres(None, 272) == ready.NEAR_METRES == 50 and ready.near_metres((800.0, 600.0), None) == 50
    assert (ready.NAME_NEAR, ready.NEARBY) == ("{} around what is kept in {}", "{} nearby")


def test_a_layer_with_nothing_to_choose_gets_no_duo():
    assert ready.offers(p.ProjectProfile((PARKING, CASH)), keys=KEYS) == []
    # alone, the richest layer gets its own duos, as before: no other layer to filter by the distance
    alone, = ready.offers(p.ProjectProfile((AMENITY, PARKING)), keys=KEYS, hints=NAMED)
    assert alone.kind == ready.AROUND  # the parkings point is a layer to filter
    only, = ready.offers(p.ProjectProfile((AMENITY,)), keys=KEYS, hints=NAMED)
    assert only.kind == ready.ALONE and not any(widget["field"] in ("osm_type", "photo") for widget in widgets(only)
                                                if "field" in widget)


def test_the_layer_asked_about_is_offered_even_when_richer_ones_fill_the_offers():
    """propose_panels for the roads: the roads, with the best layers around them, the amenities among them."""
    found = ready.offers(LA_VALETTE, hints=NAMED, keys=KEYS, current="r", limit=2)
    assert [(offer.named(), offer.duos[0].below[0]["targets"]) for offer in found] == [
        ("Routes and the layers around", ["a", "t", "c"])]


def test_no_offer_around_filters_the_layer_another_one_chooses_in():
    """Two sources and their layers around: the second is none of the layers around the first, and the first none
    of the layers around the second; each filters three layers at most, those it counts."""
    trees = L("h", "Arbres", p.POINT, 400, BOX, key="fid", span=(800.0, 800.0), fields=(
        F("fid", p.INTEGER, technical=True, distinct=400), F("essence", p.TEXT, "Essence", distinct=8,
                                                            values=tuple("abcdefgh"), null_share=0.0)))
    wifi = L("w", "Bornes", p.POINT, 50, BOX, key="fid", span=(800.0, 800.0), fields=(
        F("fid", p.INTEGER, technical=True, distinct=50), F("debit", p.TEXT, "Débit", distinct=3,
                                                           values=("1", "2", "3"), null_share=0.0)))
    city = p.ProjectProfile(LA_VALETTE.layers + (trees, wifi))
    found = ready.offers(city, hints=NAMED, keys=KEYS | {"h": "fid", "w": "fid"}, current="a")
    around = {offer.duos[0].below[0]["layer"]: offer.duos[0].below[0]["targets"] for offer in found}
    assert len(found) == 2 and around["a"] == ["t", "r", "h"], around
    second, = set(around) - {"a"}
    assert second not in around["a"] and "a" not in around[second] and len(around[second]) == 3


def test_a_layer_of_too_many_features_is_no_source_and_still_filtered():
    """The spatial filter below reads every feature the layer above shows at each Filter, on the main thread."""
    from dataclasses import replace
    big = replace(AMENITY, feature_count=ready.MOST_AROUND + 1)
    found = ready.offers(p.ProjectProfile((big, TOURISM, ROADS)), hints=NAMED, keys=KEYS, current="a")
    assert [offer.named() for offer in found] == ["Tourisme et monuments and the layers around"]
    assert found[0].duos[0].below[0]["targets"] == ["a", "r"]


def test_a_layer_without_key_nor_name_filters_the_others_around_too():
    """Layers of memory, as the agent's bench makes them: no key, no name. Every feature they show still filters the
    others: an expression each one passes, that compares something (``spatial.chooses``)."""
    from core.modules.spatial import chooses

    def zoned(layer_id, name):
        return L(layer_id, name, p.POINT, 30, span=(29.0, 29.0), fields=(
            F("zone", p.TEXT, distinct=3, values=("east", "north", "south"), null_share=0.0),
            F("height", p.REAL, distinct=30, minimum=2.5, maximum=31.5, null_share=0.0)))
    towns = L("m", "communes", p.POLYGON, 50, span=(20000.0, 20000.0), fields=(
        F("name", p.TEXT, distinct=50, null_share=0.0), F("pop", p.INTEGER, distinct=48, minimum=10, maximum=9000)))
    every = p.ProjectProfile((towns, zoned("pa", "parcels"), zoned("b", "buildings")))
    rows = [offer.duos[0].below[0] for current in ("b", "m") for offer in ready.offers(every, current=current)]
    assert [(row["layer"], row["targets"]) for row in rows] == [("b", ["m", "pa"]), ("m", ["b", "pa"])]
    assert [row["expression"] for row in rows] == ['"zone" IS NOT NULL OR "zone" IS NULL',
                                                   '"name" IS NOT NULL OR "name" IS NULL']
    assert all(chooses(row) for row in rows)


def test_no_more_than_three_offers_and_none_already_there():
    assert len(offers(limit=1)) == 1 and offers(limit=0) == []
    first = offers()[0].duos[0]
    made = [dict(rows=[dict(kind=widget["kind"], layer_id=widget["layer"], field=widget.get("field", ""))
                       for widget in half]) for half in (first.above, first.below)]
    assert [offer.named() for offer in offers(modules=made)][0] == "Tourisme et monuments and the layers around"


def test_the_words_go_through_the_translation_of_the_caller():
    french = {ready.NAME_AROUND: "{} et les couches autour", ready.WHY_AROUND: "Sans clé : les autres couches à {} m",
              ready.WITHIN: "À {} m"}
    offer = offers()[0]
    words = lambda text: french.get(text, text)  # noqa: E731
    assert (offer.named(words), offer.reason(words)) == ("Aménités et les couches autour",
                                                       "Sans clé : les autres couches à 150 m")
    assert ready.said(offer.duos[0].below[0]["title"], words) == "À 150 m"
