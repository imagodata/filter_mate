# -*- coding: utf-8 -*-
"""The icon that suits a panel (core/modules/icon_choice.py), asked on 22/12/2026."""
import pytest

from core.modules import icon_choice, icons

pytestmark = pytest.mark.unit


def test_every_key_names_an_icon_offered():
    assert icon_choice.check() == []


@pytest.mark.parametrize("title, word", [
    ("Parcelles", "parcel"), ("Bâtiments remarquables", "building"), ("BatimentsRemarquables", "building"),
    ("nb_logements", "house"), ("Écoles et collèges", "school"), ("Réseau électrique HTA", "power"),
    ("Arbres d'alignement", "tree"), ("Pistes cyclables", "bike"), ("Parkings", "parking"), ("Parking lot", "parking"),
    ("Parcs et jardins", "leaf"), ("Trame verte et bleue", "leaf"), ("Occupation du sol", "soil"), ("PLU", "zoning"),
    ("Cours d'eau", "river"), ("Plans d'eau", "water"), ("Population INSEE", "people"), ("Communes", "boundary"),
    ("Métropole de Lyon", "boundary"), ("Bornes incendie", "fire"), ("Photovoltaïque", "solar"),
    ("Gares SNCF", "train"), ("Monuments historiques", "heritage"), ("Historique", "history"),
    ("Risque inondation", "flood"), ("Schools", "school"), ("Gebäude", "building"), ("Calles", "road"),
])
def test_a_title_names_the_icon_of_its_subject(title, word):
    assert icon_choice.title_icon(title) == icons.WORDS[word]


@pytest.mark.parametrize("title", ["Ventes", "Boissons", "Fermeture", "Pondération", "Mon panneau", "", None, 42])
def test_a_word_that_only_starts_like_a_subject_names_none(title):
    assert icon_choice.title_icon(title, "default.png") == "default.png"


def test_the_widgets_choose_when_the_title_says_nothing_a_layer_counting_more_than_a_field():
    panel = {"title": "Mon tableau", "rows": [
        {"kind": "values", "layer_name": "routes", "field": "nature"},
        {"kind": "values", "layer_name": "x", "field": "nb_logements"}]}
    assert icon_choice.panel_icon(panel) == icons.WORDS["road"]
    assert icon_choice.panel_icon(dict(panel, title="Parcelles")) == icons.WORDS["parcel"]


def test_the_kind_of_the_widgets_chooses_last():
    rows = [{"kind": "chart", "layer_name": "a"}, {"kind": "stat", "layer_name": "b"}, {"kind": "chart"}]
    assert icon_choice.panel_icon({"title": "Tableau", "rows": rows}) == icons.WORDS["chart_bars"]
    assert icon_choice.panel_icon({"title": "x", "rows": [{"kind": "unknown"}]}, "d.png") == "d.png"


def test_the_word_of_an_icon_is_the_one_the_agent_names_it_by():
    assert icon_choice.word_of("theme_parcel.svg") == "parcel"
    assert icon_choice.word_of("filter.png") == "filter_multi"  # a kept name, the same drawing
    assert icon_choice.word_of("logo.png") == "" and icon_choice.word_of(None) == ""


def _panel(name, icon, place="bottom", duo=None):
    return {"id": name, "title": name, "icon": icon, "place": place, "rows": [], **({"duo": duo} if duo else {})}


PIN, RANGE, VALUES = (icons.WORDS[word] for word in ("pin", "widget_range", "widget_values"))


def test_the_panels_of_one_layer_do_not_all_get_its_icon():
    """Three pins for « Lieux », « Note » and « Visites » (audit of 23/12/2026, B1): the first keeps the subject, the
    next ones say their first widget whose icon is free."""
    place = {"layer_name": "Lieux"}
    first = {"title": "Lieux", "rows": [dict(place, kind="pick")]}
    note = {"title": "Note", "rows": [dict(place, kind="range", field="note"), dict(place, kind="stat")]}
    visits = {"title": "Visites", "rows": [dict(place, kind="range"), dict(place, kind="values")]}
    assert [icon_choice.panel_icon(panel) for panel in (first, note, visits)] == [PIN] * 3
    taken = set()
    found = []
    for panel in (first, note, visits):
        found.append(icon_choice.panel_icon(panel, None, taken))
        taken.add(found[-1])
    assert found == [PIN, RANGE, VALUES]


def test_a_subject_taken_with_no_free_icon_among_its_widgets_keeps_it():
    panel = {"title": "Lieux", "rows": [{"kind": "range"}, {"kind": "unknown"}]}
    assert icon_choice.panel_icon(panel, None, {PIN, RANGE}) == PIN
    assert icon_choice.panel_icon({"title": "Lieux", "rows": []}, None, {PIN}) == PIN
    assert icon_choice.panel_icon({"title": "x", "rows": []}, None, {PIN}) is None


def test_the_siblings_are_the_icons_the_tabs_show():
    """A duo is one tab, with the icon of its panel above; an old name counts for the drawing it shares."""
    modules = [_panel("m1", PIN), _panel("m2", RANGE, "top"), _panel("m3", VALUES, duo="m2"),
               _panel("m4", "layer.png")]
    assert icon_choice.siblings(modules, "m1") == {RANGE, PIN}  # « layer.png » is drawn as the pin; m3 is under m2
    assert icon_choice.siblings(modules, "m2") == {PIN}
    assert icon_choice.siblings(modules, "m3") == set()  # it shows on no tab
    assert icon_choice.siblings(modules) == {PIN, RANGE}
    assert icon_choice.siblings(modules[:2], "m2", "m1") == set()  # about to open with m1, which leaves its tab
