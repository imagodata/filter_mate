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
