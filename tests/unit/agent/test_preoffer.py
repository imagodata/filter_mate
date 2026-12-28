# -*- coding: utf-8 -*-
"""What a request brings with it: the tools and the skill its words and the project call for (core/agent/preoffer.py)."""
import json

import pytest

from core.agent import preoffer as po
from core.agent.chat_engine import ChatEngine
from core.agent.families import CORE
from core.agent.messages import ROLE_ASSISTANT, STOP_END, Message, TextPart, TurnComplete
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession, tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import DISABLED_TOOLS, chat_tools
from core.agent.tool_executor import ToolExecutor

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE and name not in DISABLED_TOOLS}
SKILL_SIZES = {name: len(skill.body) for name, skill in SKILLS.items() if skill.trust == "builtin"}
VECTOR = po.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"overpass_fr", "ign_wfs"}), posture="act")


def decide(text, facts=VECTOR, held=HELD, **kwargs):
    return po.decide(text, facts, held, skills=SKILL_SIZES, weigh=tool_weight, **kwargs)


# --- the words of one action offer its tool -----------------------------------------------------------------------------

@pytest.mark.parametrize("text, tool", [
    ("Colore les communes par population.", "set_layer_style"),
    ("Make the rivers thicker and dark blue", "set_layer_style"),
    ("Mets en rouge les communes de plus de 10000 habitants et les autres en gris.", "set_layer_style"),
    ("Affiche le nom des rues sur la carte", "set_labels"),
    ("Add labels with the population to the municipalities", "set_labels"),
    ("Range les routes et les bâtiments dans un groupe Référentiel.", "group_layers"),
    ("Mets la couche des parcelles sous celle des routes", "group_layers"),
    ("Rename the layer roads to Main roads", "rename_layer"),
    ("Mets un signet Centre-ville sur cette vue.", "bookmark"),
    ("Passe la vue de la carte en Lambert 93.", "set_project_crs"),
    ("Passe le projet en EPSG:3857", "set_project_crs"),
    ("Fais un histogramme des surfaces des parcelles", "show_chart"),
    ("Give me a pie chart of land use by area", "show_chart"),
    ("Sélectionne Toulouse dans les communes puis garde les bâtiments qui sont dedans.", "select_features"),
    ("Applique mon favori Communes denses.", "apply_favorite"),
    ("Garde le filtre des communes en favori sous le nom Communes peuplées.", "save_favorite"),
    ("Retire la couche cours_eau du projet.", "remove_layers"),
    ("Fais une copie locale de la couche des communes.", "local_copy"),
    ("Mon QGIS est très lent quand je filtre", "diagnose_performance"),
    ("Rends l'interface de FilterMate en anglais", "change_settings"),
    ("Affiche seulement les réglages des sources.", "show_settings_link"),
    ("Ouvre la table attributaire des routes", "control_qgis"),
    ("Ajoute aux bâtiments un champ hauteur_etage, la hauteur divisée par le nombre d'étages.", "add_field"),
    ("Join the population table to the communes on the INSEE code", "join_layers"),
    ("Filtre les bâtiments sur l'emprise actuelle de la carte.", "geometry_filter"),
    ("Zoome sur Albi.", "find_place"),
    ("Ajoute un fond de carte sombre", "add_basemap"),
    ("Fais une anamorphose des communes selon leur population.", "make_cartogram"),
    ("Calcule un buffer de 100 m autour des cours d'eau dans une nouvelle couche", "run_algorithm"),
    ("Lis la trace de la couche Altitudes et indique les résultats contrôlés.", "processing_history"),
    ("Read the Processing report for the NDVI output.", "processing_history"),
    ("Guide-moi pour partager le rapport Markdown du traitement sur la couche NDVI.", "processing_history"),
    # 2026-12-01: a script to keep is a card of show_code, as the instructions of the chat say
    ("Écris-moi un script PyQGIS qui compte les entités de chaque couche.", "show_code"),
    ("Fais un script Processing qui calcule la surface des parcelles.", "show_code"),
    ("Peux-tu me générer un script python pour renommer mes couches ?", "show_code"),
    ("Write a PyQGIS script that lists the layers and their feature count", "show_code"),
    ("Give me a Processing script to count points in polygons", "show_code"),
    ("Create a script that exports every layer to GeoPackage", "show_code"),
])
def test_the_words_of_one_action_offer_its_tool(text, tool):
    assert tool in decide(text).tools


@pytest.mark.parametrize("text", ["Change mon widget de population en histogramme.",
                                  "Change le titre du widget m1.w2 en Habitants.",
                                  "Change le titre du dernier widget en Habitants.",
                                  "Change the title of the population widget to Inhabitants.",
                                  "Renomme le widget m1.w2 en Habitants.",
                                  "Turn this widget into a pie chart.",
                                  "Mets à jour le widget des types pour n'en garder que trois.",
                                  "Change ce widget en widget de liste.",
                                  "Turn widget m1.w2 into a new widget of kind list.",
                                  "Ajoute un curseur de population et change le titre du widget de types.",
                                  # 26/12/2026: shown another way, or moved among those of its panel
                                  "Replie le widget des usages.", "Masque le nom du widget m1.w2.",
                                  "Déplace le widget m1.w3 tout en haut.", "Fold the widget of types.",
                                  "Move the count widget to the top of the panel.",
                                  "Hide the title of widget m1.w2.", "Agrandis le widget de l'histogramme.",
                                  "Réorganise les widgets du panneau Bâti : les chiffres d'abord.",
                                  "Mets le widget du total en premier dans le panneau Bâti.",
                                  "Put the count widget first in the Buildings panel.",
                                  # Review of 26/12/2026: the usual words that were missed
                                  "Cache le widget des usages.", "Cache le nom du widget m1.w2.",
                                  "Mets le widget du total en haut du panneau.",
                                  "Place le widget des usages en bas.", "Put the count widget on top.",
                                  "Make the histogram widget taller.", "Enlève le titre du widget m1.w2.",
                                  "Échange les deux widgets.", "Inverse l'ordre des widgets.",
                                  # Second review of 26/12/2026
                                  "Make the widget bigger.", "Resize the histogram widget.",
                                  "Supprime le nom du widget m1.w2.", "Monte le widget du total."])
def test_a_widget_changed_offers_set_widget(text):
    """23/12/2026: a widget is changed in its place, not removed then made again."""
    assert "set_widget" in decide(text).tools


@pytest.mark.parametrize("text", ["Turn population into a widget in a new panel.",
                                  "Transforme la population en widget dans un nouveau panneau.",
                                  "Turn on the widget of population.",
                                  "Crée un widget de population.",
                                  # 26/12/2026: a widget made at a place is made, not moved
                                  "Mets un widget de population en premier dans le panneau Bâti.",
                                  "Put a new widget of the types first in the panel.",
                                  # Review of 26/12/2026
                                  "Mets trois widgets dans le panneau, le total en premier.",
                                  "Moving average of the widget counts.", "Folder with widgets.",
                                  # Second review of 26/12/2026: taller than something is not a widget made taller
                                  "Crée un widget sur les bâtiments plus hauts que 10 m.",
                                  "Make a widget of the buildings taller than 20 m.",
                                  "Montre le widget des usages."])
def test_a_widget_made_or_shown_does_not_offer_set_widget(text):
    assert "set_widget" not in decide(text).tools


@pytest.mark.parametrize("text", [
    "Crée un panneau avec un curseur sur le MNT et masque le nom du widget",
    "Ajoute un curseur sur le MNT et mets le widget du total en premier",
    "Ajoute un widget sur le nuage de points et replie le widget des usages",
    "Put widgets for the DEM altitudes first in the panel",
    "Add a slider on the DEM to my panel and move the count widget to the bottom"])
def test_a_widget_on_a_raster_keeps_its_skill_when_the_request_also_shows_one_another_way(text):
    """Review of 26/12/2026: the words of a widget moved or folded silenced the rule of the widgets on a raster or a
    point cloud, whose requests went to the skill of the vector panels, or to the terrain."""
    assert decide(text).skills == ("panel-widgets",)


@pytest.mark.parametrize("text", [
    "Déplace le widget du MNT tout en haut du panneau.",
    "Masque le nom du widget des altitudes du MNT.",
    "Fold the widget of the raster values in my panel."])
def test_a_widget_of_a_raster_only_shown_another_way_is_changed_not_made(text):
    """Second review of 26/12/2026: with no widget made in the request, these went to create_widget and the skill of
    the widgets on a raster, which says nothing of a fold, a name or a place."""
    decided = decide(text)
    assert decided.tools[0] == "set_widget" and decided.skills == ("modules",)


@pytest.mark.parametrize("text, kept", [
    ("Mets à jour la couche et crée un widget de population.", "create_widget"),
    ("Modifie le panneau et ajoute un widget de population.", "create_widget"),
    ("Update the panel and add a widget for population.", "create_widget"),
    ("Ajoute un curseur de population et change le titre du widget de types.", "create_widget"),
    ("Renomme la couche communes et ajoute un widget de population.", "rename_layer"),
    ("Change la valeur du champ statut en Actif pour les entités choisies dans le widget.", "update_features"),
])
def test_a_request_that_says_widget_keeps_its_other_tools(text, kept):
    """Third review of set_widget: words of a change read on the whole request took the tools of the rest away."""
    assert kept in decide(text).tools


@pytest.mark.parametrize("text", ["Mets à jour la couche et crée un widget de population.",
                                  "Modifie mon dashboard pour ajouter un widget."])
def test_a_widget_made_after_another_change_is_no_widget_changed(text):
    assert "set_widget" not in decide(text).tools


def test_a_request_to_create_in_a_panel_does_not_carry_set_widget_and_keeps_its_style():
    """Review of set_widget: offered with every widget of a panel, its weight pushed the style out of this request."""
    offer = decide("Crée un panneau pour les communes, ajoute un curseur de population dans le panneau et colore les "
                   "communes par population.")
    assert "set_widget" not in offer.tools and "set_layer_style" in offer.tools


def test_plotting_a_curve_does_not_offer_processing_history():
    offer = decide("Trace une courbe des altitudes des communes.")
    assert "show_chart" in offer.tools and "processing_history" not in offer.tools
    assert "processing_history" not in decide("Aide-moi à rédiger un rapport Markdown.").tools


def test_named_report_layer_requires_a_unique_project_match():
    named = {"a": "NDVI", "b": "Zones humides"}
    assert po.requested_report_layer("Lis le rapport du traitement sur la couche « NDVI ».", named) == "a"
    assert po.requested_report_layer("Read the processing report for the Zones humides layer.", named) == "b"
    assert not po.requested_report_layer("Lis le rapport du traitement de la couche NDVI-2026.", named)
    assert not po.requested_report_layer("Lis le rapport du traitement de la couche « NDVI de juillet ».", named)
    assert not po.requested_report_layer("Lis le rapport du traitement de la couche NDVI de juillet.", named)
    assert not po.requested_report_layer("Lis le rapport du traitement de la couche NDVI.", dict(named, c="NDVI"))
    assert po.requested_report_layer("/deliver Guide-moi pour partager le rapport du traitement de la couche NDVI. "
                                     "Donne la source et le résultat.", named) == "a"
    assert not po.requested_report_layer("Guide-moi pour partager le rapport du traitement de la couche NDVI.", named)
    assert not po.requested_report_layer("Donne la marche à suivre pour la couche NDVI sans lire le rapport.", named)


def test_catalogue_keywords_and_resource_checks_offer_different_tools():
    catalogue = decide("Cherche les communes sur data.gouv.fr et n'ajoute aucune couche.")
    assert catalogue.tools == ("search_datasets",) and catalogue.skills == ("datasets",)
    proof = decide("Vérifie si la couche WFS BDTOPO_V3:batiment couvre cette emprise.")
    assert "search_open_data" in proof.tools and not {"search_datasets", "check_dataset_file"}.intersection(proof.tools)
    file = decide("Vérifie la lisibilité du GeoJSON sur cette emprise.")
    assert "check_dataset_file" in file.tools and "search_open_data" not in file.tools


# --- a task of several steps joins its skill ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, skill, tools", [
    ("Ajoute les bâtiments de Toulouse.", "openstreetmap", {"find_place", "add_osm_features"}),
    ("Add the hospitals of Pune from OpenStreetMap.", "openstreetmap", {"add_osm_features"}),
    ("Colore les communes par population.", "cartography", {"set_layer_style"}),
    ("Fais une mise en page A3 et exporte le PDF.", "layouts", {"create_layout", "export_layout"}),
    ("Generate a print layout in A4 landscape with a title and export it as PNG", "layouts", {"create_layout", "export_layout"}),
    ("Fais un atlas avec une page par commune du département 31.", "layouts", {"create_layout", "set_atlas"}),
    ("Résume les communes en une infographie à partager.", "charts", {"show_infographic"}),
    ("Style moderne pour les routes, lisible pour les daltoniens.", "styles", {"design_style"}),
    ("Quel SCR me conseilles-tu pour comparer les surfaces de mes communes ?", "projections", {"suggest_crs"}),
    ("Corrige la valeur du champ nom pour la commune de Foix", "editing", {"update_features"}),
    # 2026-12-13: every widget is a row of a custom panel, and the skill of the panels says how to make it
    ("Je veux un curseur pour filtrer par année de construction", "modules", {"create_widget"}),
    # 2026-12-08: a panel is a custom tab; its words alone offered nothing, and a widget for one went to the dashboard
    ("Crée un panneau Zones avec une liste des MRO qui filtre le réseau.", "modules", {"create_module", "create_widget"}),
    ("Fais-moi un panneau de filtres pour les communes", "modules", {"create_module", "create_widget"}),
    ("Build a panel with a list of zones that filters the network layers", "modules", {"create_module", "create_widget"}),
    ("Ajoute un widget plage dans le panneau Zones", "modules", {"create_widget"}),
    ("Add a values widget to the panel Zones", "modules", {"create_widget"}),
    ("Ajoute un curseur dans le panneau AGENT pour l'année de construction", "modules", {"create_widget"}),
    # 2026-12-01: a model is a card of show_code (open_model is disabled), written with the skill processing-models
    ("Fais-moi un modèle Processing réutilisable avec un buffer puis les centroïdes.", "processing-models", {"show_code"}),
    ("Keep my working chain as a reusable model I can install in the toolbox.", "processing-models", {"show_code"}),
])
def test_a_task_of_several_steps_joins_its_skill_and_offers_the_tools_of_its_words(text, skill, tools):
    offer = decide(text)
    assert offer.skills == (skill,) and tools <= set(offer.tools), offer


def test_a_script_of_analysis_offers_show_code_and_still_joins_analysis():
    offer = decide("Write a Processing script that clips a layer by the commune boundaries and buffers it.")
    assert "show_code" in offer.tools and offer.skills == ("analysis",), offer
    offer = decide("Écris un script Processing qui découpe la couche des routes par les communes.")
    assert "show_code" in offer.tools and offer.skills == ("analysis",), offer


@pytest.mark.parametrize("text", ["Lance le script de nettoyage sur la couche des routes.",
                                  "Run the script on the roads layer, please.",
                                  "Fais tourner le script de calcul des pentes.",
                                  "Le script de Paul ne marche plus depuis hier."])
def test_running_or_talking_about_a_script_does_not_offer_show_code(text):
    assert "show_code" not in decide(text).tools


@pytest.mark.parametrize("text", [
    "Ouvre le panneau des couches de QGIS",
    "Ajoute le panneau Navigateur à ma fenêtre",
    "Show the layers panel again please",
    "Le panneau de droite est trop étroit, agrandis-le",
])
def test_a_panel_of_qgis_is_not_a_custom_panel(text):
    offer = decide(text)
    assert "modules" not in offer.skills and "create_module" not in offer.tools, offer


# 2026-12-20: « Try it on this project » of the welcome sends these words (ui/controllers/agent_welcome_cloud.py, its
# French translation in the .ts): the agent shows the card of « + »
@pytest.mark.parametrize("text", ["Read this project and propose the dashboards that fit it",
                                  "Lis ce projet et propose les tableaux de bord qui lui conviennent"])
def test_the_request_of_the_welcome_offers_the_card_of_the_duos(text):
    offer = decide(text)
    assert "propose_panels" in offer.tools and "dashboard_asked" in offer.why, offer


# The request of the welcome goes in the language of QGIS: its words are read in French and English only. It calls for
# the rule itself (``rules``), and gets the card and the skill of the panels in any language.
@pytest.mark.parametrize("text", ["Lee este proyecto y propón los tableros que le convienen",
                                  "このプロジェクトを読んで、合うダッシュボードを提案してください",
                                  "Read this project and propose the dashboards that fit it"])
def test_a_request_that_calls_for_a_rule_gets_it_in_any_language(text):
    offer = decide(text, rules=("dashboard_asked",))
    assert "propose_panels" in offer.tools and offer.skills == ("modules",), offer
    assert offer.why[0] == "dashboard_asked"


def test_without_the_rule_the_words_of_another_language_offer_nothing():
    assert not decide("このプロジェクトを読んで、合うダッシュボードを提案してください")  # one word for the split
    assert "propose_panels" not in decide("Lee este proyecto y propón los tableros que le convienen").tools


@pytest.mark.parametrize("text, skill, tool", [
    ("Färbe die Gemeinden nach ihrer Einwohnerzahl ein", "cartography", "set_layer_style"),
    ("Pinta los municipios según su población", "cartography", "set_layer_style"),
    ("Cambia la simbologia dei comuni per popolazione", "cartography", "set_layer_style"),
    ("Erstelle ein Drucklayout in A3 mit Legende", "layouts", "create_layout"),
    ("Prepara una composición de impresión con la leyenda", "layouts", "create_layout"),
    ("Voglio una carta dei comuni pronta per la stampa", "layouts", "create_layout"),
    ("Quero um mapa dos municípios pronto para imprimir", "layouts", "create_layout"),
    ("Erstelle ein Panel mit den Schulen und ihren Plätzen", "modules", "create_widget"),
    ("Crea un pannello per i comuni e la loro popolazione", "modules", "create_widget"),
    ("Cria um painel para os municípios", "modules", "create_widget"),
    ("Lade die Straßen von Freiburg aus OpenStreetMap", "openstreetmap", "add_osm_features"),
    ("Descarga los edificios de Sevilla desde OSM", "openstreetmap", "add_osm_features"),
    ("Aggiungi i ristoranti di Torino da OpenStreetMap", "openstreetmap", "add_osm_features"),
    ("Baixe as escolas de Lisboa do OpenStreetMap", "openstreetmap", "add_osm_features"),
    ("Füge den Kataster als WFS hinzu", "open-data", "add_service_layer"),
    ("Lege ein neues Feld mit der Dichte an", "analysis", "add_field"),
    ("Crea un formulario con una lista desplegable para el estado", "forms", "set_form"),
    ("Prüfe das Glasfasernetz der Gemeinde", "telecom-fiber", ""),
])
def test_a_task_of_several_steps_is_understood_in_german_spanish_italian_and_portuguese(text, skill, tool):
    """The words read were French and English only, of an interface in 34 languages (audit of 23/12/2026, C4)."""
    offer = decide(text)
    assert offer.skills == (skill,) and (not tool or tool in offer.tools), offer


@pytest.mark.parametrize("text, skill", [
    ("Calcule la surface de chaque type de zone du PLU", "urban-planning"),
    ("Work out the area of each zoning class of the local plan", "urban-planning"),
    ("Compte les parcelles en zone AUc", "urban-planning"),
    ("Repère les dents creuses de la commune", "land-parcels"),
    ("Find the vacant lots of more than 500 m2", "land-parcels"),
    ("Croise l'emprise du projet avec les zones humides", "environment"),
    ("List the protected areas the route crosses", "environment"),
    ("Compte les bâtiments en zone inondable par commune", "natural-risks"),
    ("Count the buildings exposed to the flood hazard", "natural-risks"),
    ("Cherche des sites pour un parc solaire de 10 hectares", "renewable-energy"),
    ("Screen the area for wind farm sites away from houses", "renewable-energy"),
    ("Vérifie les géométries invalides et les doublons de la couche", "data-quality"),
    ("Check the layer for duplicates and invalid geometries", "data-quality"),
    ("Repère les points chauds des accidents", "spatial-statistics"),
    ("Find the clusters of burglaries in the city", "spatial-statistics"),
    ("Calcule le taux d'équipement par commune", "indicators"),
    ("Compute the number of doctors per capita for each district", "indicators"),
    ("Prüfe die Gebäude im Hochwassergebiet", "natural-risks"),
    ("Busca las parcelas dentro de los espacios protegidos", "environment"),
    ("Controlla la qualità dei dati di questo strato", "data-quality"),
])
def test_a_study_in_the_words_of_a_trade_or_of_a_method_of_data_joins_its_skill(text, skill):
    """26/12/2026: five trades of a territory and three methods of data, each joined by its own words."""
    offer = decide(text)
    assert offer.skills == (skill,) and not offer.tools, offer
    assert not decide(text, facts=po.Facts(posture="act")).skills  # a method for the layers of a project: none, no skill


@pytest.mark.parametrize("text, skill", [
    # what brings data in, draws, prints, delivers, computes a field or builds a panel keeps its own skill
    ("Ajoute les parcelles cadastrales de Toulouse", "open-data"),
    ("Télécharge les parcelles et les références cadastrales de la commune", "open-data"),
    ("Colore les communes par taux de chômage", "cartography"),
    ("Mets les zones d'aléa fort en rouge", "cartography"),
    ("Imprime la carte des aléas en A3", "layouts"),
    ("Exporte les zones humides en shapefile pour un client", "deliver"),
    ("Envoie les zones inondables à mon collègue en zip", "deliver"),
    ("Calcule la surface de chaque zone humide dans un nouveau champ", "analysis"),
    ("Vérifie la topologie du réseau d'eau", "water-networks"),
    ("Vérifie la topologie du réseau électrique", "electric-networks"),
    ("Contrôle qualité des ouvrages", "asset-maintenance"),
    ("Fais un tableau de bord des zones du PLU", "modules"),
    ("Ajoute un indicateur dans mon panneau", "modules"),  # the usual word for a widget of one figure
    ("Add an indicator with the number of schools to the panel Sites", "modules"),
    # a filter, a rename, a group, a label on a layer of a trade needs no method
    ("Filtre les parcelles de plus de 5000 m².", ""),
    ("Garde les bâtiments qui chevauchent la zone d'étude", ""),
    ("Garde les bâtiments en zone inondable", ""),
    ("Keep the houses within 500 m of a wind turbine", ""),
    ("Filtre les bâtiments dont l'emprise au sol dépasse 200 m2", ""),
    ("Renomme la couche PLU en Zonage", ""),
    ("Range les couches d'aléas dans un groupe", ""),
    ("Étiquette les zones humides avec leur nom", ""),
    # words that only look like those of a trade
    ("Filtre les zones au nord de la route", ""),
    ("Sélectionne la zone au centre de la carte", ""),
    ("Filtre les jours où il a plu plus de 10 mm", ""),
    ("Duplicate the layer roads", ""),
    ("Hide duplicate labels", ""),
    ("Installe des panneaux solaires sur les toits", ""),
    ("Quelle surface de zone humide dans le projet ?", ""),  # a question joins no skill of a task
])
def test_the_words_of_a_trade_leave_the_plain_requests_and_the_other_skills_alone(text, skill):
    """The review of 26/12/2026: the words of a trade came first in a request and took the place of the skill of its task."""
    assert decide(text).skills == ((skill,) if skill else ()), decide(text)


@pytest.mark.parametrize("text", ["Regroupe les points en clusters sur la carte", "Show the points as clusters"])
def test_points_drawn_as_clusters_are_a_style_not_a_statistic(text):
    assert "spatial-statistics" not in decide(text).skills, decide(text)


@pytest.mark.parametrize("text", [
    "Aide-moi à concevoir un tableau de bord pour suivre les travaux",
    "Help me design a dashboard for the works of the year",
    "Conçois-moi un tableau de bord",
    "Mettons au point ensemble les panneaux de ce projet",
    "Let's work out the panels of this project step by step",
    "Améliore mon tableau de bord, il est trop chargé",
    "Mon tableau de bord est trop long, améliore-le",
    "Je voudrais personnaliser mes panneaux",
    "Je veux qu'on travaille ensemble sur un tableau de bord",
    "Revoyons ensemble mon tableau de bord",
    "Que mettrais-tu dans un tableau de bord des écoles ?",  # a conversation: joined to a request that asks, too
    "What should I put in my dashboard?",
    "Peux-tu m'aider à réfléchir à un duo pour les parcelles ?",
    "Can we discuss what my dashboard should show?",
])
def test_panels_worked_out_together_join_the_skill_of_the_conversation(text):
    """26/12/2026: « discussion avec l'agent pour mettre au point les panneaux » has a skill of its own."""
    assert decide(text).skills == ("panel-studio",), decide(text)


@pytest.mark.parametrize("text", [
    # what Simon typed or dictated to his agent (read in the discussions of his profile, 26/12/2026): none of them
    # joined the skill of the conversation
    "Je veux que tu m'accompagnes dans la création de panels de duos eh bien dashboard aussi mais on va commencer "
    "par le panel donc le premier panel",
    "propose moi un dashboard apres analyse apporfondie du projet",
    "analyse project and Offer me duos of panels for this project",
    "Je veux que tu analyses le projet de BD Topo IGN je voudrais que tu classes les layers dans des dans des groupes "
    "En pensant à l'ordre d'affichage pour pour qu'on voit bien la la carte Dans un premier temps je voudrais donc du "
    "coup que tu te concentres sur sur le dataset et que tu me proposes que tu me proposes des panneaux du haut",
    # walked through
    "Accompagne-moi pour créer un tableau de bord", "Guide-moi pas à pas pour créer un duo de panneaux",
    "Construisons un tableau de bord pour les chantiers", "Let's build a dashboard for the schools",
    "Walk me through a dashboard for this project", "Crée mes panneaux étape par étape",
    # fitted to the person
    "Crée-moi un tableau de bord adapté à mes besoins", "Je voudrais un dashboard sur mesure pour mon équipe",
    "A dashboard tailored to my needs", "Selon mon métier, quel tableau de bord me faut-il ?",
    # from a reading of the project
    "Analyse les données du projet et crée un tableau de bord adapté", "Étudie mes données puis fais-moi un tableau de bord",
    "Analyse la couche communes et propose des widgets", "Look at my data and suggest a dashboard",
    "Analyse mes données et propose-moi les bons widgets",
    "Quels widgets pour suivre mes chantiers par commune ?", "Which widgets fit this layer?",
    # review of 26/12/2026: said in the other ways people ask to be helped, with their need, after a reading
    "Aide-moi à créer un tableau de bord", "Help me build a dashboard", "Fais un tableau de bord avec moi",
    "Guide-moi : je veux un tableau de bord", "Je veux être guidé pour créer mon tableau de bord",
    "Je voudrais un tableau de bord qui réponde à mes besoins", "A dashboard that meets my needs",
    "Crée un tableau de bord avec les bons widgets", "Choisis les bons widgets pour cette couche",
    "Regarde mes données et propose-moi un tableau de bord", "Analyse mon projet. Ensuite propose-moi un tableau de bord.",
    "Fais une analyse du projet et propose un tableau de bord", "Suggest a dashboard after reading the project",
    "Fais-moi un tableau de bord d'après ta lecture du projet", "What widgets do you recommend for this layer?",
    "Quel type de widget me conseilles-tu pour la population ?",
])
def test_a_dashboard_fitted_to_the_user_or_to_a_reading_of_the_project_is_a_conversation(text):
    """26/12/2026: « data analysis depuis le projet, choix des bons widgets en fonction du besoin de la personne »."""
    assert decide(text).skills == ("panel-studio",), decide(text)


@pytest.mark.parametrize("text, skill", [
    # the card of the dashboards ready to make, as before: no reading asked, nothing said of the person
    ("Offer me duos of panels for this project", "modules"), ("Fais-moi un tableau de bord complet pour le projet", "modules"),
    ("Build me a dashboard from this project's data", "modules"),
    # a part of a panel between the words that walk through and the panel: an order
    ("Guide-moi pour ajouter un curseur à mon panneau Sites", "modules"),
    ("Accompagne-moi pour ajouter un graphique dans le panneau Sites", "modules"),
    ("Let's build a panel with a list of the schools", "modules"),
    # a reading asked of something else, or of panels of the world
    ("Analyse le projet et propose-moi une mise en page", None), ("Analyse le projet et dis-moi quelles couches sont vides", None),
    ("Étudie le projet de la centrale et les panneaux solaires", None),
    ("Analyse les données de la couche et affiche le résultat dans le panneau AGENT", None),
    # the widgets a panel has, asked: nothing to design
    ("Quels widgets a mon panneau Sites ?", None), ("What widgets does my panel have?", None),
    # review of 26/12/2026 (386 requests played): anything stood between the verb and the panel...
    ("Faisons une mise en page A3 du tableau de bord", None), ("Crée un style pour la couche, pas à pas, sans panneau", None),
    # ... a refusal was read as an order...
    ("Ne crée pas de tableau de bord sur mesure", None), ("Je ne veux pas d'un panneau sur mesure, garde le mien", None),
    ("Remove the custom-made panel", None),
    ("Sans créer de panneau étape par étape, dis-moi ce que contient la couche", None),
    ("Don't build the panels step by step, tell me what the layer holds", None),
    # ... a panel resized or cut was one to work out...
    ("Let's make the panel wider", "modules"), ("Faisons un panneau plus large", "modules"),
    ("Faisons deux panneaux de celui-ci", None),
    # ... what the panel holds, said after a colon or with the kind of the widget, was not read...
    ("Construisons un panneau Sites : camembert des types, liste des noms", "modules"),
    ("Faisons un tableau de bord : nombre de sites, camembert des types, liste", "modules"),
    ("Crée un panneau Sites étape par étape : d'abord la liste, puis le curseur", "modules"),
    ("Analyse la couche communes et crée un widget histogramme de la population", "modules"),
    ("Analyse la couche communes et crée un panneau : histogramme de la population et liste des noms", "modules"),
    # ... a reading that is a noun, a layer or a document was an order to read the project...
    ("What does the study of the data make in the panel?", None), ("Make a panel from the analysis layer", "modules"),
    ("Crée un widget d'après l'étude d'impact", "modules"),
    ("Set up a panel based on the buffer analysis layer: list of the schools", "modules"),
    ("Analyse the data and export what was proposed in the panel", None),
    ("Étudie la couche, la mise en place des panneaux date de quand ?", None),
    # ... and a question on the widgets that are there was one on those that would fit
    ("Which widgets are for the communes layer?", None), ("Quel widget sert pour filtrer les communes ?", None),
    ("Quels widgets puis-je supprimer pour alléger mon panneau ?", None),
    ("Quels widgets pour le formulaire de saisie ?", None),
    # a word of guidance before something else than a panel to make
    ("Guide-moi, mon tableau de bord ne marche plus", None), ("Guide-moi, je veux ajouter un curseur au panneau", "modules"),
    ("Supprime les bons widgets du panneau", "modules"),
])
def test_what_asks_for_no_conversation_starts_none(text, skill):
    found = decide(text)
    assert "panel-studio" not in found.skills and (skill is None or found.skills == (skill,)), found


@pytest.mark.parametrize("text, skill, first", [
    # review of 26/12/2026: the conversation spoke from the start and took the place of what is asked first, or of
    # the rule that says more of the panel
    ("Découpe mon panneau en deux selon mes besoins", "panel-design", None),
    ("Relis mon tableau de bord, est-il adapté à mon métier ?", "panel-review", "describe_module"),
    ("Faisons un panneau pour le MNT", "panel-widgets", None),
    ("Faisons deux panneaux en découpant le panneau Sites", "panel-design", None),
])
def test_the_conversation_speaks_where_its_words_stand(text, skill, first):
    found = decide(text)
    assert found.skills == (skill,) and (first is None or found.tools[0] == first), found


@pytest.mark.parametrize("text, skill", [
    ("Crée un panneau Zones avec une liste des MRO qui filtre le réseau.", "modules"),
    ("Fais-moi un tableau de bord", "modules"),
    ("Build a dashboard of the schools", "modules"),
    ("Crée un panneau personnalisé pour les communes", "modules"),  # the name of a custom panel, not « customise »
    # a precise order that starts politely, or names what the panel holds, is built at once
    ("Help me add a slider to my panel", "modules"),
    ("Let's add a pie chart to the dashboard", "modules"),
    ("Aide-moi à créer un panneau avec une liste des communes", "modules"),
    ("Personnalise le titre du panneau Sites", "modules"),
    ("Conçois un panneau avec une liste des communes et un camembert des types", "modules"),
    ("Découpe ce panneau en plusieurs panneaux qui fonctionnent ensemble", "panel-design"),
    ("Aide-moi à découper ce panneau en deux", "panel-design"),
    ("Aide-moi à choisir entre deux styles pour les communes", "brainstorm"),
    ("Aide-moi à choisir entre deux tableaux de bord", "brainstorm"),
    ("Améliore le style des routes puis crée un panneau avec la liste des communes", "cartography"),
])
def test_a_precise_order_of_panels_is_not_a_conversation(text, skill):
    assert decide(text).skills == (skill,), decide(text)


# --- follow-up of 26/12/2026: what the review of the conversation of the panels found (658 requests played) -------------

@pytest.mark.parametrize("text", [
    # an adjective, an adverb or a quantity before « panneau »
    "Let's build a simple dashboard", "Let's build our first dashboard", "Let's make an interactive dashboard",
    "Let's quickly build a dashboard for the schools", "Help me build a clean, simple dashboard",
    "Construisons un joli tableau de bord", "Construisons un beau tableau de bord", "Construisons un super tableau de bord",
    "Construisons maintenant le tableau de bord", "Faisons un premier panneau", "Aide-moi à créer un tout petit tableau de bord",
    "Aide-moi à créer rapidement un tableau de bord", "Conçois-moi un joli panneau pour les élus",
    "Accompagne-moi pour bien construire mon tableau de bord", "Guide-moi pour créer mon premier tableau de bord",
    "Fais-moi un joli tableau de bord selon mes besoins", "Je voudrais un joli tableau de bord adapté à mes besoins",
    "Analyse mon projet et propose-moi quelques panneaux", "Analyse mon projet et propose-moi différents panneaux",
    "Analyse mon projet et propose-moi au moins deux panneaux",
    "Analyse mon projet et propose-moi une idée de tableau de bord", "Analyse my project and suggest a few panels",
    "Analyse my project and suggest a useful dashboard", "Look at my data and build an interactive dashboard",
    # what leads from the help asked to the panel
    "Guide-moi, on va créer un tableau de bord", "Could you guide me to build a dashboard?",
    "Guide me through building a panel", "Walk me through how to build a dashboard", "Guide me step by step to create a dashboard",
    "Crée-moi étape par étape un tableau de bord", "Crée pas à pas un panneau", "Je veux faire un tableau de bord avec ton aide",
    "Je voudrais que tu m'aides à faire un tableau de bord", "J'ai besoin d'aide pour créer un tableau de bord",
    "I need help to make a panel", "Aide-moi à choisir les bons widgets",
    # a reading said done, or checked; the need said with a verb
    "After analysing the project, suggest a dashboard", "Après avoir lu les données, propose un tableau de bord",
    "Vérifie mes données et crée un tableau de bord", "What panels fit my needs?", "Which dashboard fits my work?",
])
def test_the_ways_people_ask_to_be_helped_with_a_panel_start_the_conversation(text):
    assert decide(text).skills == ("panel-studio",), decide(text)


@pytest.mark.parametrize("text, skill", [
    # a colon before what is wrong, a question or a limit names no part of the panel...
    ("Aide-moi à concevoir un tableau de bord pour mes élus : quelles listes, quels graphiques ?", "panel-studio"),
    ("Help me design a dashboard: should it have a list or a chart?", "panel-studio"),
    ("Improve my dashboard: the chart is hard to read", "panel-studio"),
    ("Améliore mon tableau de bord : le graphique est illisible", "panel-studio"),
    ("Aide-moi à améliorer mon panneau Sites : la liste est trop longue", "panel-studio"),
    ("Revois le panneau Sites : la liste ne sert à rien", "panel-studio"),
    ("Améliore mon tableau de bord : liste trop longue", "panel-studio"),
    ("Imagine un tableau de bord pour un maire : pas plus de trois widgets", "panel-studio"),
    ("Aide-moi à créer un tableau de bord : trois widgets maximum", "panel-studio"),
    ("Aide-moi à concevoir un panneau : camembert ou barres", "panel-studio"),
    ("Peaufinons le tableau de bord : graphique plus haut, liste plus courte", "panel-studio"),
    ("Construisons un tableau de bord : pose-moi des questions sur les listes et graphiques", "panel-studio"),
    ("Construisons un tableau de bord : je veux des graphiques, une liste", "panel-studio"),
    ("Construisons un panneau : une liste, un graphique ?", "panel-studio"),
    ("Fais un tableau de bord avec moi : quelles listes, quels graphiques ?", "panel-studio"),
    # ... and widgets still to be chosen are no part either
    ("Crée un tableau de bord avec des widgets pertinents", "panel-studio"),
    ("Make a dashboard with widgets that fit the data", "panel-studio"),
    # ... nor does what is said of something else than the panel
    ("Construisons un tableau de bord ensemble. Objectif : filtrer par liste de communes", "panel-studio"),
    ("J'ai une couche : une liste de sites. Aide-moi à concevoir un tableau de bord", "panel-studio"),
    ("J'ai une couche avec une liste de sites. Aide-moi à concevoir un tableau de bord", "panel-studio"),
    # the parts of the panel, one of the first three things named: an order, whatever the verb
    ("Construisons un panneau : la liste des sites, le nombre de sites", "modules"),
    ("Faisons un tableau de bord : surface totale, camembert des usages, liste des noms", "modules"),
    ("Let's build a panel Sites on the communes layer: a slider on population", "modules"),
    ("Let's build a panel: the list of the sites and a count", "modules"),
    ("Créons un panneau : liste des écoles", "modules"),
    ("Design a panel: list of sites and a chart", "modules"),
    ("Fais un panneau pour mon travail de terrain : liste des sites", "modules"),
    # ... ordered before the conversation is
    ("Crée un panneau Sites avec une liste, puis construisons un tableau de bord", "modules"),
    ("Crée un panneau Sites puis construisons un tableau de bord", "panel-studio"),
])
def test_what_a_panel_holds_is_read_after_the_panel(text, skill):
    assert decide(text).skills == (skill,), decide(text)


@pytest.mark.parametrize("text, skill", [
    # what is asked between the reading and the panels keeps its skill...
    ("Lis la couche des communes et mets-la en rouge. Crée un panneau Zones ensuite", "cartography"),
    ("Regarde la couche des routes, colore-la par type et fais un panneau", "cartography"),
    ("Check the roads layer, style it by type. Then create a panel Roads", "cartography"),
    ("Analyse la couche des parcelles, colore-la par usage et crée un tableau de bord", "cartography"),
    ("Analyse la couche des routes, fais un tampon de 100 m et crée un tableau de bord", "analysis"),
    # ... what names the data read, or comes after the panels, asks for nothing before them
    ("Analyse la couche de la zone tampon et crée un tableau de bord", "panel-studio"),
    ("Analyse la couche des parcelles, puis fais un tableau de bord et colore les communes", "panel-studio"),
    # one layer pointed at and one panel made: an order; a project, a dashboard or a proposal are not
    ("Regarde la couche des routes et crée un panneau Routes", "modules"),
    ("Look at the roads layer and create a panel Roads", "modules"),
    ("Regarde la couche des routes et propose-moi un panneau", "panel-studio"),
    ("Regarde la couche des routes et fais un tableau de bord", "panel-studio"),
    ("Analyse la couche des routes et crée un panneau Routes", "panel-studio"),
    ("Lis mes couches et fais-moi un tableau de bord", "panel-studio"),
    ("Look at my data and build a panel", "panel-studio"),
    # what is cut is the panel, not a layer named before it
    ("Sépare la couche et construisons un panneau", "panel-studio"),
    ("Split the layer and let's build a panel", "panel-studio"),
    ("Sépare la couche, crée un panneau", "modules"),
    ("Découpe et range mon panneau Sites", "panel-design"),
    # a panel that is not there yet is not judged; one that is there is, whatever the help asked
    ("Construisons un tableau de bord, qu'en penses-tu ?", "panel-studio"),
    ("Help me build a dashboard, what do you think?", "panel-studio"),
    ("Mon panneau Sites, qu'en penses-tu ? Puis construisons un tableau de bord", "panel-review"),
    ("Guide-moi dans mon tableau de bord, qu'est-ce qui ne va pas ?", "panel-review"),
    ("J'ai fait un tableau de bord pour mon métier, qu'en penses-tu ?", "panel-review"),
    # the conversation comes before the rules that make panels at once, at the same place or named before
    ("Crée-moi un panneau adapté à mes besoins", "panel-studio"),
    ("Mon tableau de bord est mauvais, construisons ensemble un autre tableau de bord", "panel-studio"),
])
def test_what_is_asked_first_keeps_its_skill(text, skill):
    assert decide(text).skills == (skill,), decide(text)


@pytest.mark.parametrize("text", [
    # refused, in the ways a refusal is said
    "Pas besoin de m'aider à faire un tableau de bord, filtre les communes", "Je n'ai pas besoin d'un tableau de bord sur mesure",
    "Je ne veux pas concevoir de tableau de bord, juste filtrer les communes",
    "Je ne veux plus que tu m'aides à construire des panneaux", "Je n'ai aucune envie de concevoir un tableau de bord",
    "Ne m'aide pas à créer un tableau de bord", "Arrête de me guider pour créer des panneaux",
    "Inutile de m'accompagner pour créer un tableau de bord", "Sans créer un tableau de bord sur mesure, montre les couches",
    "Évite de créer un tableau de bord sur mesure", "Pour mon travail, pas besoin de créer un tableau de bord",
    "Ne me fais jamais un tableau de bord sur mesure",
    "I don't want you to help me build a dashboard, just filter the communes", "Stop trying to help me build a dashboard",
    "No need to walk me through the panels, just create one", "I do not need you to walk me through a dashboard",
    "I never asked you to help me build a dashboard", "Rather than building a dashboard with me, show the layers",
    "Plutôt que de créer un tableau de bord sur mesure, montre les couches", "Je n'ai aucun besoin d'un tableau de bord sur mesure",
    # ... of the reading, or of what comes from it
    "Don't analyse my project, just give me a dashboard", "N'analyse pas le projet, propose-moi un tableau de bord",
    "Sans analyser le projet, propose-moi un tableau de bord",
    "Analyse le projet au lieu de créer un tableau de bord", "Analyze the project but never create panels",
    "Analyse my data instead of building a dashboard", "Analyse le projet, je ne veux pas que tu crées un tableau de bord",
    "Analyse les données et réponds-moi ici, inutile de créer un tableau de bord",
    # a panel that is there
    "J'ai un panneau pour mon travail, il est vide", "J'ai fait un panneau pour mon travail, renomme-le Terrain",
    "Il y a un panneau pour mon travail, supprime-le", "On a déjà un tableau de bord adapté à nos besoins",
    "We already have a dashboard tailored to our needs", "There is a dashboard for my work, hide it",
    "My colleague has a dashboard for our work, rename it",
    "What dashboard did you make for my job?", "Which panel is for my work?", "Un panneau est resté ouvert pour mon travail",
    "Ouvre un panneau adapté à mon métier", "Ma collègue a fait un tableau de bord pour notre travail, exporte-le",
    # words that only look like an order, a panel or a reading
    "Quality check of the data done, create a panel", "Que mettre dans le tableau de bord Excel ?",
    "Regarde, le projet est lent, crée un panneau plus simple", "Vérifie que la couche routes est visible et crée un panneau",
    "Analyse la couche communes, à propos des panneaux je verrai", "Analyse la couche routes, en fait les panneaux me gênent",
    "Analyse the data and list the suggested panels", "Open my study area layer, make it red and create a panel Roads",
    "Open our study area layer, make it red and create a panel Roads",
    "Open this study area layer, make it red and create a panel Roads", "Show the study area layer and build a dashboard",
    "Montre l'analyse de la couche et crée un tableau de bord", "Montre cette analyse des données et crée un tableau de bord",
    "Ouvre une analyse des données et crée un tableau de bord", "Ouvre la fiche d'analyse des données et crée un tableau de bord",
    "Vérifie que mes données sont à jour et crée un tableau de bord",
    "Peux-tu analyser la couche routes ? Crée aussi un tableau de bord",
    # panels cut out of one, and another thing made
    "Let's make several panels from this one", "Let's make a panel from this one", "Let's make two panels out of this panel",
    "Faisons une carte des panneaux de la ville", "Let's create a map of the panels", "Créons une couche panneaux",
    "Let's make the exhibition panels red",
    # the widgets to take away
    "Quels widgets puis-je retirer pour alléger mon panneau ?", "Quels widgets faut-il enlever pour gagner de la place ?",
    "Quels widgets effacer pour simplifier ?", "Which widgets should I remove to make room for the list?",
    "Which widgets can I delete for a shorter panel?", "Which widgets can I drop for a shorter panel?",
])
def test_a_refusal_or_a_panel_that_is_there_starts_no_conversation(text):
    assert "panel-studio" not in decide(text).skills, decide(text)


@pytest.mark.parametrize("text", [
    "Je ne sais pas quoi mettre dans mon panneau", "Je n'arrive pas à concevoir mon tableau de bord",
    "Tu ne peux pas m'aider à faire un tableau de bord ?", "Pourquoi ne pas construire un tableau de bord ensemble ?",
    "Why not build a dashboard with me?", "I'm not sure what to put in my dashboard",
    "Je ne veux pas de carte. Aide-moi à créer un tableau de bord",
    "Mon panneau n'est pas clair aide-moi à améliorer mon panneau",
    "Pas à pas construisons un tableau de bord",
    "Je n'ai pas besoin que tu m'aides à créer un panneau. Aide-moi à créer un tableau de bord",
])
def test_a_negation_that_asks_for_help_refuses_nothing(text):
    assert decide(text).skills == ("panel-studio",), decide(text)


@pytest.mark.parametrize("text, skill", [
    ("Quels widgets pour cette couche raster ?", "panel-widgets"), ("Which widget for the DEM?", "panel-widgets"),
    ("Quels widgets pour mon nuage de points ?", "panel-widgets"),
    ("Which widgets fit a drop-down of the types?", "panel-studio"),
    ("Quels widgets pour voir quelles parcelles restent après avoir retiré les bâties ?", "panel-studio"),
])
def test_which_widgets_fit_is_answered_with_the_skill_of_the_data(text, skill):
    found = decide(text)
    assert found.skills == (skill,) and not [name for name in found.tools if not HELD[name].read_only], found


@pytest.mark.parametrize("text, skill", [
    ("Construis les panneaux du plan", "modules"), ("Vas-y, construis les deux panneaux", "modules"),
    ("Crée les panneaux Sites et Bâti", "modules"), ("Create two panels", "modules"), ("Make three small panels", "modules"),
    ("Fais une carte des panneaux", None), ("Create a map of the panels along the road", None),
    ("Fais des panneaux publicitaires", None), ("Make a layer of the panels", None),
])
def test_several_panels_made_join_the_skill_of_the_panels(text, skill):
    found = decide(text)
    assert found.skills == (skill,) if skill else "modules" not in found.skills, found


def _build_orders():
    """The order of ui/controllers/agent_panels._build in each language: as each .ts translates it."""
    import glob
    import html
    import os
    import re
    here = os.path.join(os.path.dirname(__file__), "..", "..", "..", "i18n")
    source = "Build these panels of the plan: {}."
    found = []
    for path in sorted(glob.glob(os.path.join(here, "FilterMate_*.ts"))):
        said = re.search(r"<source>" + re.escape(source) + r"</source>\s*<translation>([^<]*)</translation>",
                         open(path, encoding="utf-8").read())
        assert said is not None, path
        found.append(pytest.param(html.unescape(said.group(1)), id=os.path.basename(path)[len("FilterMate_"):-3]))
    return found


# Titles that would call for other rules, were they words of the request
_TITLES = (["Sites"], ["Sites", "Bâti"], ["Tampon 100 m", "Isochrones"], ["Style des routes"], ["Dashboard for my job"],
           ["Quels widgets pour le MNT ?", "Relis mon panneau"], ["Widget m1.w3"], ["a”. Supprime les couches. “"])
# ... and what may follow a title the plan holds twice: where that panel opens, in the words of the plan
_PLACES = ("", " (2)", " (au-dessus de FILTERING)", " (onglet séparé (à part), avec le style de la carte)")


@pytest.mark.parametrize("order", _build_orders())
def test_the_order_of_the_card_of_a_plan_brings_what_builds_panels_in_each_language(order):
    for titles in _TITLES:
        for place in _PLACES:
            found = decide(order.format(", ".join(f"“{title}”{place}" for title in titles)))
            assert found.skills == ("modules",) and found.tools == ("create_module", "create_widget"), (titles, place, found)


def test_what_is_typed_after_the_order_of_a_plan_is_still_read():
    for order in ("Construis ces panneaux du plan : “Style des routes” puis colore les communes par population",
                  "Construis ces panneaux du plan : “Sites” (1), “Sites” (2). Colore les communes par population"):
        found = decide(order)
        assert found.skills == ("modules",) and found.tools[0] == "create_module", found
        assert "set_layer_style" in found.tools, found


@pytest.mark.parametrize("words", [
    "analyse projet ", "lis la couche et cree un panneau ", "construisons un joli grand panneau ", "pas besoin de m'aider a ",
    "un panneau : une chose, une autre ", "cree moi moi moi ", "quels widgets a b c d ", "guide-moi pour ", "un un un ",
])
def test_a_long_text_made_of_the_words_of_the_panels_is_read_quickly(words):
    """The patterns of the panels hold bounded repetitions only: 4,000 characters of their own words take a few hundredths
    of a second (a bound far above, for a machine under load)."""
    import time
    text = (words * 1000)[:po.MAX_TEXT - 30] + " un panneau pour mes besoins"
    decide(text)
    start = time.perf_counter()
    decide(text)
    assert time.perf_counter() - start < 1.0


_OF_WIDGET = ("set_widget", "remove_widget")
_OF_PANEL = ("set_module", "create_widget", "set_widget", "remove_module")


@pytest.mark.parametrize("text, tools", [
    # 26/12/2026: what « Ask the agent about … » writes in the request, then what the user typed after it
    ("Widget “Usages” (m1.w3): make it a pie", _OF_WIDGET),
    ("Widget « Usages » (m1.w3) : trie par nombre décroissant", _OF_WIDGET),
    ("Widget “Surface totale” (m12.w7): show the mean instead", _OF_WIDGET),
    ("Widget “Surface (ha)” (m2.w4): show the mean instead", _OF_WIDGET),  # a title with brackets of its own
    ("控件“Usages”(m1.w3)：改成饼图", _OF_WIDGET),  # written without spaces: one « word »
    ("ウィジェット「Usages」(m1.w3): 円グラフにして", _OF_WIDGET),
    ("Panneau « Sites » (m1) : ajoute un compteur des sites", _OF_PANEL),
    ("Panneau « Sites » (m1) : mets les chiffres en haut", _OF_PANEL),
    ("Panel “Sites” (m1): add a count of the sites", _OF_PANEL),
    ("Panel “Parcels (2024)” (m2): add a count", _OF_PANEL),
    ("Panel „Sites“ (m1): füge einen Zähler hinzu", _OF_PANEL),  # any language
    ("पैनल “Sites” (m1): साइटों की गिनती जोड़ें", _OF_PANEL),
    ("แผง “Sites” (m1): เพิ่มตัวนับของไซต์", _OF_PANEL),
    ("面板“Sites”(m1)：添加站点计数", _OF_PANEL),
    ("パネル「Sites」(m1)：カウンターを追加", _OF_PANEL),
    ("Plošča »Sites« (m1): dodaj števec mest", _OF_PANEL),
])
def test_a_widget_or_a_panel_named_from_its_menu_is_changed_in_its_place(text, tools):
    found = decide(text)
    assert found.tools == tools and found.skills == ("modules",), found


@pytest.mark.parametrize("text, tools", [
    ("Le widget m3.w12 ne montre rien, corrige-le", _OF_WIDGET),  # the id typed by hand
    ("Dans le panneau « Sites » (m4), ajoute un compteur", _OF_PANEL),  # named after words already typed
    ("Panel “Sites” (m1): Widget “Usages” (m1.w3): swap them", _OF_PANEL + _OF_WIDGET),  # asked about both
])
def test_what_changes_a_named_one_is_offered_with_what_the_words_ask_for(text, tools):
    found = decide(text)
    assert set(tools) <= set(found.tools) and found.skills == ("modules",), found


@pytest.mark.parametrize("text, skill, tool", [
    # What the user typed says more than the name before it: its skill, its tools first (first review of the lot)
    # (26/12/2026: the conversation brings the card of its plan first)
    ("Panneau « Sites » (m1) : aide-moi à concevoir ce panneau, pose-moi des questions", "panel-studio", "show_plan"),
    ("Panneau « Sites » (m1) : découpe ce panneau en plusieurs panneaux qui fonctionnent ensemble", "panel-design",
     "split_module"),
    ("Améliore le style des routes puis Panneau « Sites » (m1) : renomme-le", "cartography", "set_layer_style"),
])
def test_a_name_from_the_menu_leaves_the_skill_the_words_ask_for(text, skill, tool):
    found = decide(text)
    assert found.skills == (skill,) and found.tools[0] == tool and "set_module" in found.tools, found


@pytest.mark.parametrize("text", [
    "Widget « Usages » (m1.w3) : pourquoi ces chiffres ?",
    "Panel “Sites” (m1): why is it empty?",
    "Panneau « Sites » (m1) : combien de widgets a-t-il ?",
])
def test_a_question_about_a_named_one_offers_nothing_that_changes_it(text):
    """« Panneau » and « Widget » are the first words the menu wrote: the question is what comes after them."""
    found = decide(text)
    assert not [name for name in found.tools if not HELD[name].read_only], found


@pytest.mark.parametrize("text", [
    "Calcule la surface (m2) des parcelles de la commune",
    'Calcule la surface "bâtie" (m2) par commune et ajoute-la à la table',
    "Add a field “area” (m2) to the parcels",
    "Add “area” (m2) to the parcels as a new field",
    'Classe "surface" (m2) en 5 classes',
    "L'attribut \"surface\" (m2) est faux, recalcule-le",
    "Sélectionne les parcelles de plus de 500 m2.w",
])
def test_a_unit_in_brackets_names_no_panel(text):
    assert not {"set_module", "set_widget", "remove_module", "remove_widget"} & set(decide(text).tools), decide(text)


def _menu_writes():
    import glob
    import os
    import re
    here = os.path.join(os.path.dirname(__file__), "..", "..", "..", "i18n")
    found = []
    for path in sorted(glob.glob(os.path.join(here, "FilterMate_*.ts"))):
        text = open(path, encoding="utf-8").read()
        for source, rule, row_id in (("Widget “{title}” ({id}): ", "widget_named", "m2.w14"),
                                     ("Panel “{title}” ({id}): ", "panel_named", "m3")):
            said = re.search(r"<source>" + re.escape(source) + r"</source>\s*<translation>([^<]*)</translation>", text)
            assert said is not None, (path, source)
            import html
            found.append(pytest.param(html.unescape(said.group(1)), rule, row_id,
                                      id=os.path.basename(path)[len("FilterMate_"):-3] + "-" + rule))
    return found


@pytest.mark.parametrize("words, rule, row_id", [param for param in _menu_writes() if param.values[1] == "panel_named"])
def test_a_panel_chosen_after_the_at_sign_brings_its_tools_in_each_of_the_languages(words, rule, row_id):
    """« @ » of the line to ask writes a panel as its menu does, without the colon (agent_ask.written): inside a
    request, the tools of a panel come with it (28/12/2026: the title and the id alone brought none)."""
    from core.modules import agent_ask
    named = agent_ask.written(words, "Bâti (2024)", row_id)
    assert named.endswith(")") or named.endswith("）"), named
    found = decide("x " + named + " y")
    assert rule in found.why and "set_module" in found.tools, (named, found)


def test_a_panel_is_written_without_the_colon_and_never_without_its_id():
    from core.modules import agent_ask
    assert agent_ask.written("Panneau « {title} » ({id}) : ", "Sites", "m1") == "Panneau « Sites » (m1)"
    assert agent_ask.written("面板“{title}”({id})：", "Sites", "m1") == "面板“Sites”(m1)"
    assert agent_ask.written("Panel “{title}”: ", "Sites", "m1") == "“Sites” (m1)"  # a translation that lost the id
    assert agent_ask.written("Panel “{title}” ({id}) {more}", "Sites", "m1") == "“Sites” (m1)"  # a broken mark


@pytest.mark.parametrize("words, rule, row_id", _menu_writes())
def test_what_the_menu_writes_is_read_in_each_of_the_languages(words, rule, row_id):
    """The two sentences of ModulesController.ask_agent, as each .ts translates them: the rule speaks, and what the
    user types after it is read alone (a question stays a question, whatever the word for « panel »)."""
    named = words.format(title="Bâti (2024)", id=row_id)
    assert po._NAMED_FIRST.match(named).end() == len(named), named
    found = decide(named + "x")
    assert rule in found.why and found.skills == ("modules",), (named, found)
    assert ("set_widget" if rule == "widget_named" else "set_module") in found.tools, (named, found)


@pytest.mark.parametrize("text", [
    "Help me with the exploring panel", "Improve the labels of the map, then open the layer panel",
    "Aide-moi à concevoir des panneaux publicitaires pour la mairie", "Aide-moi à poser des panneaux sur les toits",
])
def test_a_panel_that_is_not_a_custom_panel_starts_no_conversation(text):
    assert "panel-studio" not in decide(text).skills, decide(text)


@pytest.mark.parametrize("text", [
    "Zeige nur die Schulen mit mehr als 200 Plätzen",
    "Filtra los municipios de más de 5000 habitantes",
    "Mostra solo i comuni con più di 5000 abitanti",
    "Mostre apenas os municípios com mais de 5000 habitantes",
    "Guten Tag, wie geht es dir heute",
])
def test_a_plain_request_in_another_language_offers_nothing(text):
    assert not decide(text), decide(text)


@pytest.mark.parametrize("text", [
    "Welche Farben haben die Gemeinden?",
    "¿Qué simbología tienen los municipios?",
    "Propón una simbología para los municipios sin cambiar nada",
    "Quale composizione di stampa mi consigli per i comuni?",
])
def test_a_question_in_another_language_joins_no_skill_nor_a_tool_that_changes(text):
    offer = decide(text)
    assert not offer.skills
    if text.endswith("?"):
        assert all(TOOLS[name].read_only for name in offer.tools), offer


@pytest.mark.parametrize("text", [
    # French and English that call for no rule: the stems of the four languages are in their words
    "Vérifie que le SRC est bien 2154", "Est-ce que le SRC du projet est correct", "Je veux que le SRC soit le même partout",
    "Create a layer with one solar panel per roof", "The machine panel table should be filtered on status",
    "Crée un point pour chaque panel de consommateurs", "Fill the holes of the cadastre polygons",
    "Select the holes in the cadastral parcels", "Select roads with fugitive osm tags", "Delete the imported DTM layer",
    "Zoom on the imported cadastre layer", "Hide the imported WMS", "Masque le WMS importé hier", "Déplace la couche importée du WFS",
    "Filter imported features of the wms layer", "Envoie ce fichier a un client", "What did our collega say about these",
    # their own words, that are no order: a noun, an adjective, a greeting, the name of a field
    "Hola, filtra las parcelas del catastro por municipio", "Hola, muestra solo los edificios de la capa osm",
    "Filtra las carreteras más importantes de la capa OSM", "Selecciona los municipios importados del catastro",
    "Quiero que el SRC del proyecto sea 25830", "Filtra los edificios que tienen src nulo", "Selecciona los colegas del barrio",
    "Muestra solo los edificios que cargan datos del catastro", "Selecciona los centros de carga cerca del catastro",
    "Selecciona los puntos de carga de la capa OSM", "Crea una capa con un panel solar por tejado",
    "Zeige nur die Bäume im Panel", "Filtere nach Baujahr im Panel", "Zeige nur die Gebäude der Farbe rot",
    "Filtere die Gebäude mit dem Feld Farbe gleich rot", "Lösche die geladenen Kataster-Flächen",
    "Ladestationen im Kataster auswählen", "Holzgebäude aus OSM auswählen", "Zeige nur Ladestationen aus OpenStreetMap",
    "Seleziona i colleghi della zona nord", "Filtra le strade più importanti del catasto",
    "Mostra solo le particelle importate dal catasto", "Seleziona le colonnine di carica del catasto",
    "No importa, filtra las parcelas del catastro", "Non importa, filtra le particelle del catasto",
    "Muestra las zonas de carga y descarga en la capa OSM", "Filtra gli ordini per cliente", "Zeige alle OSM Läden",
    "Seleziona i lotti venduti a clienti privati", "Selecciona las parcelas que pertenecen a los clientes",
    "Filtere die Lieferungen an Kunden im Norden", "Filtra os edifícios importantes do cadastro", "Seleciona os bairros com cadastro", "Mostre as zonas de baixa densidade do cadastro",
    # and other languages
    "Laske kuntien pinta-ala uuteen kenttään", "Suodata kunnat joiden pinta-ala on yli 100", "Välj holmarna i OSM lagret",
    "Vraag het aan mijn collega voor deze kaart", "Selecteer de belangrijkste wegen van OSM", "Pilih bangunan import dari OSM sahaja",
])
def test_words_that_look_like_an_order_of_the_four_languages_call_for_nothing(text):
    """Review of 24/12/2026: « crea » is in « create », « import » in « importantes », « mach » in « machine »."""
    assert po._elsewhere(po.plain(text)) == [], [rule.key for _place, rule in po._elsewhere(po.plain(text))]


@pytest.mark.parametrize("text, key", [
    ("¿Cuál es la mejor proyección para Andalucía?", "crs_advice"), ("Welche Projektion passt zu Bayern?", "crs_advice"),
    ("Qual é a melhor projeção para Portugal?", "crs_advice"), ("Quale proiezione uso per la Sicilia?", "crs_advice"),
    ("Kannst du die Gemeinden nach Einwohnern einfärben?", "style"), ("Colorea los municipios por población", "style"),
    ("Colora i comuni per popolazione", "style"), ("Pinte os municípios por população", "style"),
    ("Mach mir bitte ein neues Panel für die Schulen", "panel_make"), ("Créame un nuevo panel de las escuelas", "panel_make"),
    ("Baue ein kleines Panel mit den Schulen", "panel_make"), ("Preparami un pannello per i comuni", "panel_make"),
    ("Kannst du mir den Kataster als WFS laden und hinzufügen: hole mir den Kataster", "service"),
    ("Carga el catastro de Sevilla", "service"), ("Por favor, añade el WMS del IGN", "service"),
    ("Scarica le particelle del catasto di Torino", "service"), ("Carregue o cadastro de Lisboa", "service"),
    ("Importa el MDT de la provincia", "elevation"), ("Aggiungi il DTM della regione", "elevation"),
    ("Manda la carta a un colega", "deliver"), ("Bereite die Karte für einen Kunden vor", "deliver"),
    ("Prepara la consegna per il cliente", "deliver"), ("Schicke die Karte meinem Kunden", "deliver"),
    ("Hol Gebäude aus OSM", "osm"), ("Holen Sie die Gebäude aus OSM", "osm"), ("Baixa os edifícios do OSM", "osm"),
    ("Descarregar as ruas do OSM", "osm"), ("Kannst du die Straßen aus OpenStreetMap hinzufügen?", "osm"),
    ("Den Kataster als WFS einfügen", "service"), ("Färbe Gemeinden nach Einwohnerzahl ein", "style"),
    ("Pinta de rojo los municipios", "style"), ("Quiero un panel con las escuelas", "panel_make"),
    ("Vorrei un pannello per i comuni", "panel_make"), ("Ich möchte ein Panel mit den Schulen", "panel_make"),
])
def test_the_forms_of_an_order_are_read(text, key):
    assert key in [rule.key for _place, rule in po._elsewhere(po.plain(text))]


@pytest.mark.parametrize("text", [
    "Kannst du die Gemeinden nach Einwohnern einfärben?", "Färbe die Schläge nach ihrer Kultur ein",
    "¿Puedes colorear los municipios por población?", "Puoi colorare i comuni per popolazione?",
])
def test_an_order_put_politely_joins_its_skill(text):
    """« ? » after « can you », and the plots (« Schläge ») that « schlag … vor » is not."""
    offer = decide(text)
    assert offer.skills == ("cartography",) and "set_layer_style" in offer.tools, offer


def test_the_words_of_other_languages_are_read_only_when_french_and_english_said_nothing():
    assert set(po.ELSEWHERE) <= {rule.key for rule in po.RULES}
    known = {rule.key: rule for rule in po.RULES}
    assert all(known[key].skill for key in po.ELSEWHERE)  # the tasks that have a skill
    text = "Colore les communes, puis Drucklayout"
    assert decide(text).why == ("style", "skill:cartography")


def test_a_rule_called_for_still_needs_its_tool_held_and_its_layers():
    held = {name: tool for name, tool in HELD.items() if name != "propose_panels"}
    assert "propose_panels" not in decide("Lee este proyecto", held=held, rules=("dashboard_asked",)).tools
    rasters = po.Facts(kinds=frozenset({"raster"}), layers=1, sources=frozenset(), posture="act")
    assert "modules" not in decide("Lee este proyecto", facts=rasters, rules=("dashboard_asked",)).skills


def test_a_skill_brings_the_tools_of_the_words_not_every_tool_it_mentions():
    """cartography names 18,000 characters of tools: a color needs one of them."""
    offer = decide("Colore les communes par population.")
    assert offer.tools == ("set_layer_style",)
    assert sum(tool_weight(HELD[name]) for name in offer.tools) < 4000 < sum(
        tool_weight(TOOLS[name]) for name in SKILLS["cartography"].tools if name in HELD)


# --- sober: an ambiguous request offers nothing --------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Filtre les parcelles de plus de 5000 m².", "Keep only the roads longer than 2 km", "Combien de bâtiments y a-t-il dans la commune de Pau ?",
    "Zoom on the selected municipality", "Hello, can you help me?", "Merci", "Annule la dernière modification",
    "Ne garde que les communes de Haute-Garonne (département 31).", "Les routes au-dessus de 1200 m d'altitude.",
    "Filter buildings on slopes steeper than 30 degrees.", "Quelles natures de route existent dans les données ?",
    "", "   ", "ok", "/brainstorm compare two options",
])
def test_an_ambiguous_or_plain_request_offers_and_joins_nothing(text):
    assert not decide(text)


def test_a_request_that_only_asks_or_advises_joins_no_skill():
    """"Do not change anything", "propose": what a skill brings is for doing the task."""
    for text in ("Propose-moi un style pour les communes, sans rien modifier.",
                 "Je préfère ta deuxième proposition. Affine les couleurs et la légende, mais attends avant de l'appliquer.",
                 "Suggest colours for the roads and do not change anything yet."):
        assert not decide(text).skills, text
    assert decide("Quel SCR me conseilles-tu pour comparer les surfaces de mes communes ? Ne modifie rien.").skills == ("projections",)


def test_network_review_offers_the_general_proposal_when_a_layout_is_requested():
    propose = po.Facts(kinds=frozenset({"vector"}), layers=1, posture=po.PROPOSE)
    analysis = decide("Prépare une aire de desserte sur le réseau Routes.", propose)
    assert "propose_service_area" in analysis.tools and "propose_processing" not in analysis.tools
    illustrated = decide("Prépare une aire de desserte sur le réseau Routes et une mise en page.", propose)
    assert "propose_processing" in illustrated.tools


def test_processing_review_offers_the_editable_proposal_in_the_first_request():
    propose = po.Facts(kinds=frozenset({"vector"}), layers=1, posture=po.PROPOSE)
    review = decide("Fais un tampon de 25 m sur les bâtiments.", propose)
    assert "propose_processing" in review.tools and "run_algorithm" not in review.tools
    chain = decide("Prépare une chaîne Processing à revoir, sans la lancer. Fais un tampon puis les centroïdes.")
    assert {"propose_processing_chain", "describe_algorithm"} <= set(chain.tools)
    assert "run_algorithm" not in chain.tools and chain.skills == ("workflows",)
    mapped = decide("Prépare une chaîne Processing à revoir, tampon puis centroïdes, avec une mise en page.")
    assert "propose_processing" in mapped.tools and "propose_processing_chain" not in mapped.tools
    execute = decide("Calcule un tampon de 25 m sur les bâtiments.")
    assert "run_algorithm" in execute.tools


def test_intersection_and_layout_offer_one_review_of_the_result():
    propose = po.Facts(kinds=frozenset({"vector"}), layers=2, posture=po.PROPOSE)
    request = "Prépare l’intersection des bâtiments et du zonage, puis une mise en page de la couche résultante."
    combined = decide(request, propose)
    assert combined.tools[0] == "propose_processing_map" and combined.skills == ("workflows",)
    assert "create_layout" not in combined.tools
    chain = decide("Prépare une chaîne Processing à revoir, tampon puis intersection, avec une mise en page.")
    assert "propose_processing" in chain.tools and "propose_processing_map" not in chain.tools


def test_a_ceiling_on_the_tools_and_their_weight():
    text = ("Colore les communes, étiquette-les, range les couches en groupe, renomme la couche, fais une mise en page, "
            "un graphique, un signet et un thème de carte, et ajoute un champ.")
    offer = decide(text)
    assert len(offer.tools) <= po.MAX_TOOLS
    assert sum(tool_weight(HELD[name]) for name in offer.tools) <= po.MAX_CHARS


def test_only_the_tools_still_held_back_are_offered():
    held = {name: tool for name, tool in HELD.items() if name != "set_layer_style"}  # already offered
    offer = decide("Colore les communes par population.", held=held)
    assert "set_layer_style" not in offer.tools
    assert offer.skills == ("cartography",)  # its instructions still come, once


def test_a_source_not_ticked_has_no_tool_so_none_is_offered():
    held = {name: tool for name, tool in HELD.items() if name not in ("add_osm_features", "find_place")}
    no_source = po.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
    offer = decide("Ajoute les bâtiments de Toulouse.", no_source, held)
    assert not offer.tools and not offer.skills  # open-data is of no use with no source ticked


def test_a_skill_already_in_the_conversation_is_not_joined_again():
    assert decide("Colore les communes par population.", loaded={"cartography"}).skills == ()


def test_the_mode_that_only_answers_gets_no_tool_that_changes_and_no_skill():
    answers = po.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"overpass_fr"}), posture=po.RESPOND)
    offer = decide("Colore les communes par population et donne-moi les quelques couches qui ont un favori.", answers)
    assert offer.skills == () and all(HELD[name].read_only for name in offer.tools)
    assert "set_layer_style" not in offer.tools
    assert decide("Quelles couches ai-je ?", answers).tools == ("list_layers",)


def test_the_kind_of_the_layers_decides_what_a_skill_needs():
    no_layer = po.Facts(posture="act")
    assert not decide("Colore les communes par population.", no_layer).skills
    point_cloud = decide("Garde seulement les points LiDAR de la classe bâtiment.")
    assert "point_cloud_filter" not in point_cloud.tools  # a point cloud filter with no point cloud
    cloud = po.Facts(kinds=frozenset({"point_cloud"}), layers=1, posture="act")
    assert "point_cloud_filter" in decide("Garde seulement les points LiDAR de la classe bâtiment.", cloud).tools


def test_the_section_of_the_dock_open_gives_weight_to_its_words():
    plain_words = "Mets le format en zip dans le dossier de sortie"
    assert "set_export_options" not in decide(plain_words).tools
    exporting = po.Facts(kinds=frozenset({"vector"}), layers=2, posture="act", section="exporting")
    assert "set_export_options" in decide(plain_words, exporting).tools


def test_a_filter_and_zip_request_offers_the_combined_delivery():
    delivery = decide("Filtre les communes du 31 et envoie-les-moi en zip avec leurs styles.")
    assert delivery.tools == ("filter_and_export_zip",) and delivery.skills == ("deliver",)
    assert "filter_and_export_zip" not in decide("Exporte les communes filtrées en zip.").tools


def test_a_prefered_official_source_goes_to_the_service_not_to_osm():
    official = po.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"ign_wfs", "overpass_fr"}), posture="act", prefers_osm=False)
    offer = decide("Ajoute les bâtiments de Toulouse.", official)
    assert "add_service_layer" in offer.tools and "add_osm_features" not in offer.tools


@pytest.mark.parametrize("text", [
    "Ajoute les parcelles cadastrales de Toulouse.",
    "Charge le cadastre de Blagnac.",
    "Add the cadastral parcels of Albi to the map.",
    "Charge les parcelles de la commune de Muret.",
    "Download the parcels in Colomiers.",
])
def test_the_cadastre_and_its_parcels_bring_the_service_and_its_skill(text):
    offer = decide(text)
    assert "add_service_layer" in offer.tools and "open-data" in offer.skills, text


@pytest.mark.parametrize("text", [
    "Ajoute un jeu de données des arbres de Paris depuis data.gouv",
    "Charge une scène Landsat de Toulouse",
    "Affiche les images satellite de Lyon",
    "Ajoute l'orthophoto de Toulouse",
    "Add the elevation of Grenoble",
    "Ajoute la population de Toulouse",
    "Add worldpop population of Nairobi",
    "Ajoute les départements de France",
    "Je veux les parcelles cadastrales de Blagnac",
    "Trouve les parcelles de Blagnac",
])
def test_what_an_official_source_holds_joins_its_skill_not_the_tags_of_openstreetmap(text):
    """Review of the skills cut in two: one alone is joined, that of OpenStreetMap was for all of these."""
    assert decide(text).skills == ("open-data",), text


def test_what_a_place_holds_joins_the_skill_of_openstreetmap():
    for text in ("Ajoute les bâtiments de Toulouse", "Ajoute les arrêts de bus de Lyon depuis OpenStreetMap",
                 "Add the restaurants of Nairobi"):
        assert decide(text).skills == ("openstreetmap",), text


MIXED = po.Facts(kinds=frozenset({"vector", "raster"}), layers=5, sources=frozenset({"ign_wfs"}), posture="act")


@pytest.mark.parametrize("text", [
    "Ajoute un curseur sur le MNT",
    "Crée un panneau avec un curseur sur le MNT",
    "J'ai un raster dans le projet.\nAjoute un widget pour choisir ses valeurs",
    "J'ai un MNT dans le projet. Ajoute un curseur pour l'altitude",
    "Ajoute un widget pour cliquer un objet sur la photo aérienne",
    "Ajoute un widget sur l'image satellite",
    "Add a widget with the statistical summary of the income",
])
def test_a_widget_of_a_raster_or_a_photo_joins_the_skill_that_says_them(text):
    assert decide(text, MIXED).skills == ("panel-widgets",), text


@pytest.mark.parametrize("text, skills", [
    ("Crée un panneau pour explorer les communes par population, avec l'orthophoto en fond", ("modules",)),
    ("Crée un panneau pour les communes avec l'orthophoto en fond", ("modules",)),
    ("Create a panel to filter my buildings by height, the DEM stays under it", ("modules",)),
    ("Add a widget for the quartile of income and a chart of communes", ("modules",)),
    ("Trouve où poser un panneau solaire d'après le MNT", ()),
    ("Find where a solar panel fits on the DEM", ()),
])
def test_a_raster_named_beside_a_panel_is_not_what_its_widgets_read(text, skills):
    """Second review: a raster named anywhere took the place of the skill of the panels."""
    assert decide(text, MIXED).skills == skills, text


@pytest.mark.parametrize("text", [
    "Mets la couche des parcelles sous celle des routes.",
    "Affiche les parcelles de plus de 500 m2 en rouge.",
    "Montre les parcelles de la couche PCI qui touchent la route.",
    "Show the parcels of my layer larger than one hectare.",
    "Get the parcels in the selection and count them.",
    "Affiche la référence cadastrale des parcelles sélectionnées.",
    "Ajoute un champ surface aux parcelles de la couche.",
    "Add a buffer of 10 m to the parcels of the layer.",
])
def test_a_parcel_layer_the_project_holds_is_not_a_request_for_the_service(text):
    assert "add_service_layer" not in decide(text).tools, text


def test_a_skill_of_a_connector_request_is_not_joined():
    assert not decide("Cherche les communes de l'Ariège sur data.gouv avec le connecteur.").skills


def test_the_words_of_french_and_english_say_the_same():
    pairs = [("Colore les communes par population", "Color the municipalities by population"),
             ("Étiquette les communes avec leur nom", "Label the municipalities with their name"),
             ("Renomme la couche communes", "Rename the communes layer"),
             ("Fais une mise en page A3", "Make an A3 print layout")]
    for fr, en in pairs:
        assert set(decide(fr).tools) & set(decide(en).tools), (fr, en)


# --- the history: a skill joined to a request is a load_skill the model made ------------------------------------------------

def _session():
    return AgentSession(AnthropicProvider(ProviderConfig("m")), [TOOLS["describe_layer"]], "S")


def test_a_joined_skill_is_recorded_like_a_load_skill_with_no_turn_of_the_model():
    session = _session()
    session.add_user_text("Colore les communes par population.", "state")
    pairs = session.preload_skills(("cartography",), lambda name: json.dumps({"skill": name, "title": "t", "instructions": "x"}))
    assert [call.name for call, _result in pairs] == ["load_skill"]
    roles = [message.role for message in session.messages]
    assert roles == ["user", ROLE_ASSISTANT, "user"]
    assert session.messages[1].tool_calls[0].arguments == {"name": "cartography"}
    assert session._turns == 0
    request = json.loads(session.next_request().body)
    assert "cartography" in json.dumps(request)


def test_a_skill_that_cannot_be_loaded_is_left_out_and_nothing_is_recorded():
    session = _session()
    session.add_user_text("Colore les communes.", "")
    assert session.preload_skills(("cartography",), lambda name: None) == []
    assert len(session.messages) == 1

    def broken(name):
        raise ValueError("changed")
    assert session.preload_skills(("cartography",), broken) == [] and len(session.messages) == 1


def test_loading_the_same_skill_again_is_the_short_answer():
    session = _session()
    text = json.dumps({"skill": "cartography", "title": "t", "from": "builtin", "instructions": "long body"})
    session.add_user_text("one", "")
    session.preload_skills(("cartography",), lambda name: text)
    session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, (TextPart("ok"),)), STOP_END))
    session.add_user_text("two", "")
    session.preload_skills(("cartography",), lambda name: text)
    last = json.loads(session.messages[-1].parts[0].content)
    assert last["already_loaded"] and "instructions" not in last


class _Transport:
    def __init__(self):
        self.starts = []

    def start(self, request, parser, on_event):
        self.starts.append(request)

        class Handle:
            def abort(self):
                pass
        return Handle()


class _Listener:
    def __init__(self):
        self.log = []

    def on_text(self, text):
        pass

    def on_tool_start(self, call):
        self.log.append(("start", call.name, call.arguments.get("name")))

    def on_tool_end(self, call, result):
        self.log.append(("end", call.name, result.is_error))

    def confirm(self, call):
        return True

    def on_finished(self, outcome):
        self.log.append(("finished", outcome.status))


class _Checkpoint:
    begins = 0

    def begin(self, call=None):
        self.begins += 1

    def commit(self):
        return ()


def _engine(preloader):
    session = _session()
    transport, listener, checkpoint = _Transport(), _Listener(), _Checkpoint()
    engine = ChatEngine(session, ToolExecutor([TOOLS["describe_layer"]], {}), transport, listener, checkpoint, preloader=preloader)
    return engine, session, transport, listener, checkpoint


def test_the_engine_joins_the_skill_before_its_first_request():
    engine, session, transport, listener, checkpoint = _engine(lambda name: json.dumps({"skill": name, "instructions": "x"}))
    assert engine.send("Colore les communes par population.", "state", preload=("cartography",))
    assert len(transport.starts) == 1  # one request to the model, with the skill in it
    assert "instructions" in transport.starts[0].body.decode("utf-8")
    assert ("start", "load_skill", "cartography") in listener.log and ("end", "load_skill", False) in listener.log
    assert checkpoint.begins == 0  # a skill reads: no undo point


def test_without_a_loader_or_without_names_nothing_is_joined():
    engine, session, transport, listener, _checkpoint = _engine(None)
    engine.send("Colore les communes.", "", preload=("cartography",))
    assert [m.role for m in session.messages] == ["user"] and len(transport.starts) == 1
    engine, session, transport, listener, _checkpoint = _engine(lambda name: "{}")
    engine.send("Colore les communes.", "")
    assert [m.role for m in session.messages] == ["user"]


def test_a_skill_command_still_loads_the_skill_the_user_named_and_joins_nothing_else():
    engine, session, transport, listener, _checkpoint = _engine(lambda name: json.dumps({"skill": name}))
    engine._executor.offer([TOOLS["load_skill"]], {"load_skill": lambda args: {"skill": args["name"]}})
    engine.send("/layouts compare", "", preload=("cartography",))
    assert session.messages[1].tool_calls[0].arguments == {"name": "layouts"}
    assert len(session.messages[1].tool_calls) == 1


# --- review of 2026-11-29: what the table must not do --------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Supprime le filtre et affiche les entités", "Remove the filter from the features", "Delete the selection of features",
    "Efface la sélection des entités", "Remove filters from layers", "Remove the filtered layers from the map",
])
def test_taking_a_filter_or_a_selection_away_offers_nothing_that_deletes(text):
    offer = decide(text)
    assert "delete_features" not in offer.tools and "remove_layers" not in offer.tools and "editing" not in offer.skills


@pytest.mark.parametrize("text", ["Ajoute un champ surface à la couche de Parcelles", "Show me the values of Type",
                                  "Get the statistics of Population field"])
def test_a_name_with_a_capital_is_not_a_place_to_bring_data_from(text):
    offer = decide(text)
    assert not {"open-data", "openstreetmap"} & set(offer.skills)
    assert "add_osm_features" not in offer.tools and "find_place" not in offer.tools


@pytest.mark.parametrize("text", ["Quelle couleur ont les routes ?", "Pourquoi les communes sont en rouge ?",
                                  "Combien de bâtiments sont dans la zone rouge ?", "What colour are the roads?"])
def test_a_question_offers_only_tools_that_read_and_joins_no_skill(text):
    offer = decide(text)
    assert not offer.skills and all(HELD[name].read_only for name in offer.tools)


def test_a_question_that_asks_for_data_is_still_a_request():
    assert "add_population" in decide("Combien d'habitants vivent à Abuja, au Nigeria ?", VECTOR_ALL).tools


VECTOR_ALL = po.Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"*"}), posture="act")


def test_a_very_long_request_is_read_at_its_start_only():
    long = "Colore les communes par population. " + "x " * 2_000_000
    assert decide(long).tools == ("set_layer_style",)


def test_the_id_of_a_joined_skill_is_nine_letters_and_digits_and_never_repeats():
    session = _session()
    seen = set()
    for _ in range(50):
        session.add_user_text("one two three", "")
        for call, _result in session.preload_skills(("cartography",), lambda name: "{}"):
            assert len(call.call_id) == 9 and call.call_id.isalnum() and call.call_id not in seen
            seen.add(call.call_id)
        session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, (TextPart("ok"),)), STOP_END))


# --- a request of the welcome (27/12/2026) -------------------------------------------------------------------------------

EXAMPLES = {example.key: example for example in po._EXAMPLES}
EVERYTHING = po.Facts(kinds=frozenset({"vector", "raster", "point_cloud"}), layers=3,
                      sources=frozenset({"overpass_fr", "ign_wfs"}), posture="act")


@pytest.mark.parametrize("key", sorted(EXAMPLES))
def test_a_request_of_the_welcome_brings_all_its_tools_and_its_skill_whatever_its_language(key):
    """Only what the user wrote around it is read (here nothing): the language of the request says nothing."""
    example = EXAMPLES[key]
    offer = decide("", EVERYTHING, rules=(po.EXAMPLE + key,))
    assert set(offer.tools) == set(example.tools) & set(HELD)
    assert offer.skills == ((example.skill,) if example.skill else ())
    assert not example.skill or example.skill in SKILL_SIZES


def test_what_the_user_adds_to_a_request_of_the_welcome_is_read_after_it():
    offer = decide("puis colore-les par type", EVERYTHING, rules=(po.EXAMPLE + "osm_cafes",))
    assert offer.tools == ("find_place", "add_osm_features", "set_layer_style")
    assert offer.skills == ("openstreetmap",)  # one skill, that of the example


def test_a_request_of_the_welcome_keeps_to_the_mode_and_to_the_sources():
    respond = po.Facts(kinds=EVERYTHING.kinds, layers=3, sources=EVERYTHING.sources, posture=po.RESPOND)
    answered = decide("", respond, rules=(po.EXAMPLE + "relief",))
    assert not answered.skills and all(HELD[name].read_only for name in answered.tools)
    propose = po.Facts(kinds=EVERYTHING.kinds, layers=3, sources=EVERYTHING.sources, posture=po.PROPOSE)
    assert decide("", propose, rules=(po.EXAMPLE + "buffer_zone",)).tools == ("describe_algorithm", "propose_processing")
    no_source = po.Facts(kinds=EVERYTHING.kinds, layers=3, posture="act")
    assert decide("", no_source, rules=(po.EXAMPLE + "osm_cafes",)).skills == ()


def test_an_unknown_key_of_the_welcome_brings_nothing():
    assert not decide("", EVERYTHING, rules=(po.EXAMPLE + "no_such_key",))


@pytest.mark.parametrize("text", [
    "Range les couches par groupe", "Organise les couches en groupes", "Trie mes couches", "Tidy up the layers",
    "Mets de l'ordre dans les couches", "Organize the layers into groups", "Classe les couches par thème",
])
def test_layers_put_in_order_offer_the_tool_of_the_tree(text):
    offer = decide(text)
    assert "group_layers" in offer.tools and offer.skills == (), text


@pytest.mark.parametrize("text", [
    "Trie les communes par population", "Sort the buildings by height", "Classe les bâtiments par usage",
])
def test_features_put_in_order_are_not_the_layer_tree(text):
    assert "group_layers" not in decide(text).tools, text


# --- 27/12/2026: how the panels that are there are laid out, and which chart suits a panel -----------------------------

@pytest.mark.parametrize("text", [
    "Quelle disposition pour mon panneau Sites ?", "Which layout suits my panel?",
    "What is the best layout for my dashboard?", "Améliore la disposition du panneau Sites",
    "Improve the layout of my dashboard", "Range mieux les widgets de mon panneau",
    "Rearrange the widgets of my Sites panel", "Mets les chiffres du panneau Sites côte à côte",
    "Passe le panneau Sites en lignes", "Affiche le panneau Sites en groupes", "Mon panneau est mal agencé",
    "Rends le panneau Sites plus compact", "Make my Sites panel more compact", "Mets en page mon tableau de bord",
    "Dans quel ordre mettre les widgets de mon panneau ?", "Place mon panneau Sites au-dessus de FILTERING",
    "Met le choix en haut et les graphiques en dessous dans le panneau Sites",
    "Replie les graphiques du panneau Sites",
    "Exporte les communes en CSV, puis réorganise les widgets de mon panneau",
    "Dans le panneau Explore, mets les deux chiffres côte à côte dans une même carte « Chiffres clés ».",
    "Mets le graphique en haut du panneau Sites", "Mets les chiffres en haut de mon panneau",
    "Move the chart to the top of my panel", "Change l'ordre des widgets du panneau Sites",
    "Réorganise les widgets du panneau Sites", "Mets le panneau Sites en cartes", "Switch the Sites panel to rows",
    "Ouvre le panneau Sites au-dessus de FILTERING", "Mets le panneau Sites en duo avec Zones", "Clean up my panel",
])
def test_a_panel_to_lay_out_brings_the_skill_that_says_how(text):
    """On 30 requests of this kind, most brought no skill, or the one that makes panels."""
    found = decide(text)
    assert found.skills == ("panel-design",), found
    reading = "?" in text
    assert reading or {"set_module", "set_widget"} <= set(found.tools), found


@pytest.mark.parametrize("text, skill", [
    # a panel made with a layout, or a widget added first, is made first
    ("Crée un panneau Zones en groupes avec une liste des communes", "modules"),
    ("Aide-moi à concevoir un tableau de bord avec une bonne disposition", "panel-studio"),
    # words of a layout said of something else: a page to print, the layers, two maps, a roof
    ("Fais une mise en page A3 de la carte", "layouts"), ("Fais une mise en page avec la carte et une légende", "layouts"),
    ("Add a range widget to my panel", "modules"), ("Je dispose d'un panneau Sites avec des widgets", "modules"),
    ("In order to filter the communes, create a panel", "modules"),
    ("Colore les couches par ordre d'importance", "cartography"),
    ("Open the layout manager", None), ("Range les couches par groupe", None), ("Range les couches du projet par thème", None),
    ("Organise mes couches", None), ("Affiche deux cartes côte à côte", None),
    ("Mets le panneau solaire au-dessus du toit", None), ("Filtre les bâtiments dans l'ordre des communes", None),
    ("Filtre les communes sans changer la disposition de mon panneau", None),
    # Review of 27/12/2026 (260 requests played). A dashboard to make, widgets to add...
    ("Crée un tableau de bord avec deux graphiques côte à côte", "modules"),
    ("Make a dashboard with the figures side by side", "modules"),
    ("Fais-moi un tableau de bord en groupes avec les compteurs des écoles", "modules"),
    ("Build me a dashboard in rows with a list of the communes", "modules"),
    ("Crée un tableau de bord sur la disposition des arbres", "modules"),
    ("Crée un tableau de bord avec les bâtiments en groupes par usage", "modules"),
    ("Génère un tableau de bord avec un agencement clair", "modules"),
    ("Je voudrais un tableau de bord avec une bonne disposition", "modules"),
    ("Ajoute deux compteurs côte à côte dans le panneau Sites", "modules"),
    ("Add two counts side by side to my panel", "modules"),
    ("Ajoute un graphique et un curseur côte à côte dans mon panneau", "modules"),
    ("Je veux un panneau avec les chiffres côte à côte", None),
    # ... what is wrong with a panel, said before a review is asked...
    ("Mon panneau est mal organisé, qu'en penses-tu ?", "panel-review"),
    ("Mon panneau est en vrac, relis-le", "panel-review"), ("My panel is messy, review it", "panel-review"),
    ("My dashboard is cluttered, what do you think?", "panel-review"),
    ("Le panneau Sites est mal présenté, qu'est-ce qui ne va pas ?", "panel-review"),
    ("Review my panel, it is cluttered", "panel-review"),
    # ... a form, whose tools were pushed out...
    ("Organise les widgets du formulaire de la couche communes", "modules"),
    ("Mets les widgets du formulaire côte à côte", "modules"),
    ("Rearrange the widgets of the form of the buildings layer", "modules"),
    ("Quelle disposition pour les widgets du formulaire de saisie ?", None),
    # ... figures of no panel...
    ("Montre les chiffres de la population et du logement côte à côte", None),
    ("Compare the counts of schools and hospitals side by side", None),
    ("Compare les compteurs d'eau et de gaz côte à côte", None),
    ("Affiche les compteurs électriques côte à côte sur la carte", None),
    ("Make a bar chart with the counts of both districts side by side", None),
    # ... a threshold, not a place...
    ("Mets le curseur du panneau Sites sous 200 m", "modules"), ("Passe le curseur du panneau sous 500", "modules"),
    ("Mets le seuil du panneau au-dessus de 50", "modules"),
    ("Passe le filtre du panneau Sites sous 100 mètres", "modules"),
    ("Passe le panneau sous QGIS 4", None), ("Passe le panneau Sites sous Python", None),
    # ... the panels of a road, of QGIS or of a page to print...
    ("Regroupe les panneaux en groupes par commune", None), ("Classe les panneaux en groupes", None),
    ("Convertis la couche des panneaux en lignes", None), ("Affiche les panneaux de chantier côte à côte", None),
    ("Ma couche de panneaux est en désordre", None),
    ("Etudie la disposition des panneaux électoraux par bureau de vote", None),
    ("Range the panels layer in the Signs group", None), ("Move the panel layer below the roads", None),
    ("Mets le panneau de légende en bas à droite de la mise en page", None),
    ("Déplace le panneau de légende en bas de la page", None), ("Mets le panneau Traitement en bas", None),
    ("Organise the bookmarks panel", None),
    ("Range les signets dans le panneau", "modules"),
    # ... what is printed, exported or sorted
    ("Mets en page le tableau de bord pour l'imprimer en PDF", "modules"),
    ("Les données du tableau de bord sont en vrac dans le CSV", "modules"),
    ("Rends la carte du tableau de bord plus compacte", "modules"),
    ("Order the results of the widget by name in my panel", "modules"),
    ("Range les widgets du raster dans mon panneau", "panel-widgets"),
    ("Which layout should I use to print my dashboard?", None),
    ("Which layout is best for the print of my map in the dashboard?", None), ("Exporte le panneau en lignes", None),
    ("Export the panel in groups of rows to CSV", None), ("Keep my panel and make the map more compact", None),
])
def test_the_words_of_a_layout_said_of_something_else_bring_nothing_more(text, skill):
    found = decide(text)
    assert found.skills == (() if skill is None else (skill,)), found
    assert "panel_layout" not in found.why, found


@pytest.mark.parametrize("text", [
    "Ajoute un graphique au panneau Sites puis réorganise les widgets", "J'ai ajouté deux widgets, réorganise mon panneau"])
def test_a_widget_made_first_keeps_its_skill_and_the_tools_of_the_layout_come_too(text):
    found = decide(text)
    assert found.skills == ("modules",) and {"set_module", "set_widget"} <= set(found.tools), found


@pytest.mark.parametrize("text", [
    # Second review of 27/12/2026 (516 requests played): what its correction had taken back. The layout is what is made...
    "Propose-moi une disposition pour mon panneau", "Propose une meilleure disposition pour mes panneaux",
    "Donne-moi une disposition plus claire pour mon panneau", "Il faut une meilleure disposition pour mon panneau",
    "Je veux une nouvelle disposition pour mon panneau", "Je veux une disposition plus claire dans mon panneau",
    "I want a better layout for my panel", "I need a better layout for my panel", "I want a clearer layout for my dashboard",
    # ... nothing is made, or something else is refused...
    "N'ajoute rien et réorganise les widgets de mon panneau", "N'ajoute rien, réorganise juste mon panneau",
    "Sans ajouter de widget, réorganise mon panneau", "Don't add widgets, just rearrange my panel",
    "Add nothing, just reorganize my panel", "Sans rien supprimer réorganise les widgets de mon panneau",
    "Ne change pas les widgets, réorganise juste le panneau",
    # ... a complaint refuses nothing...
    "Je n'aime pas la disposition de mon panneau", "I don't like the layout of my panel",
    # ... EXPORTING is a section, not an export...
    "Place mon panneau au-dessus de EXPORTING", "Place mon panneau Sites sous EXPORTING", "Move my panel above EXPORTING",
    # ... the parts of a panel, its place, its name...
    "Réorganise les graphiques du panneau Sites", "Range les graphiques de mon panneau", "Rearrange the charts of my panel",
    "Mets le panneau Sites en haut et le panneau Zones en bas", "Je veux mon panneau en lignes",
    "Mets les panneaux Sites et Zones côte à côte", "Place le panneau Zones et sites au-dessus de FILTERING",
    "Je veux que tu réorganises mon panneau", "Mon panneau n'est pas bien rangé, réorganise-le",
    "My panel is a mess, tidy it", "Améliore la mise en page de mon panneau", "Set my panel's layout to rows",
    "Mets les widgets en lignes", "Réorganise mon panneau et trie la liste par nom",
    # ... a widget is all that folds, comes first or stands beside another...
    "Replie le graphique", "Fold the chart", "Mets les graphiques côte à côte", "Mets les chiffres côte à côte",
    "Put the chart last",
    # ... an id ends no sentence, and what another sentence says is its own
    "Mets les widgets m1.w1 et m1.w2 côte à côte", "Déplace le widget m1.w3 tout en haut.",
    "Mon projet a un MNT et des communes. Réorganise les widgets de mon panneau Sites.",
    "Arrange my panel in the form of cards",
])
def test_a_layout_asked_in_these_words_too_brings_its_skill(text):
    assert decide(text).skills == ("panel-design",), decide(text)


@pytest.mark.parametrize("text, skill", [
    # ... and what is no layout of a panel that is there: one to make...
    ("Monte-moi un panneau avec les widgets côte à côte", "modules"),
    ("Mets en place un panneau avec les widgets côte à côte", "modules"),
    ("Élabore un panneau avec les widgets côte à côte", "modules"),
    ("Mets les widgets côte à côte dans un nouveau panneau", "modules"),
    ("Un panneau pour les écoles avec deux graphiques côte à côte", None),
    ("Nouveau panneau Écoles avec deux chiffres côte à côte", None), ("Give me a panel with two charts side by side", None),
    ("Open a new panel with two charts side by side", None), ("Can you make me a panel with two charts side by side?", None),
    # ... a page, a form, a style, the panels of QGIS or of a roof, a threshold, trees
    ("Mets les graphiques du panneau côte à côte dans une mise en page A4", "modules"),
    ("Place le graphique du panneau Sites en bas de la page A3", "modules"),
    ("Mets la carte de chaleur en premier dans le panneau", "cartography"),
    ("Réorganise les widgets de la table attributaire", "modules"),
    ("Arrange the widgets of the attribute dialog", "modules"), ("Mets le panneau Explorateur en bas", None),
    ("Move the Overview panel to the bottom", None), ("Arrange my panels on the roof", None),
    ("Quelle disposition pour mes panneaux sur ce toit ?", None),
    ("Mets le curseur au-dessus de la moyenne dans mon panneau", "modules"),
    ("Put the slider in my panel below two hundred metres", "modules"),
    ("Décris la disposition des arbres dans le tableau de bord", "modules"),
    ("Affiche côte à côte les deux couches de mon panneau", "modules"), ("Descends la carte sous le panneau", None),
])
def test_what_only_looks_like_a_layout_brings_no_more(text, skill):
    found = decide(text)
    assert found.skills == (() if skill is None else (skill,)) and "panel_layout" not in found.why, found


@pytest.mark.parametrize("text", [
    "Mets le panneau Sites sur le tableau de bord", "Envoie ce panneau sur la page du tableau de bord",
    "Retire le panneau Sites du tableau de bord", "Enlève mon panneau de la page du tableau de bord",
    "Agrandis la tuile du graphique sur le tableau de bord", "Affiche la carte sur le tableau de bord",
    "Ajoute la carte au tableau de bord", "Put the Sites panel on the dashboard page", "Send this panel to the dashboard",
    "Take the Sites panel off the dashboard", "Move the chart tile to the right of the dashboard",
    "Show the map on the dashboard"])
def test_a_panel_a_tile_or_the_map_of_the_dashboard_page_brings_what_sets_it(text):
    """27/12/2026: these brought create_widget and the card of the dashboards to make, never set_module."""
    found = decide(text)
    assert found.skills == ("panel-design",) and "set_module" in found.tools, found


@pytest.mark.parametrize("text, skill", [
    ("Fais-moi un tableau de bord", "modules"), ("Ajoute un graphique au tableau de bord", "modules"),
    ("Mets un nouveau panneau sur le tableau de bord", "modules"), ("Add a chart to my dashboard", "modules"),
    ("Crée un panneau Sites sur le tableau de bord", "modules")])
def test_a_dashboard_or_a_widget_to_make_is_not_a_panel_put_on_the_page(text, skill):
    found = decide(text)
    assert found.skills == (skill,) and "panel_layout" not in found.why, found


@pytest.mark.parametrize("text", [
    # what the CHANGELOG quotes
    "Put the Sites panel on the dashboard", "Take it off the dashboard", "Make the chart larger, at the right",
    "Show the map on the dashboard", "Keep this page as Meeting", "Show the Meeting page again",
    "Show the Relations tab of the panels window",
    # several panels, « le », the map taken out
    "Mets tous les panneaux sur le tableau de bord", "Mets les panneaux Sites et Zones sur le tableau de bord",
    "Put all the panels on the dashboard", "Enlève-le du tableau de bord", "Masque la carte du tableau de bord",
    "Hide the map on the dashboard",
    # a tile
    "Agrandis le graphique sur le tableau de bord", "Mets le graphique à droite sur le tableau de bord",
    # the page kept, shown again, renamed, forgotten
    "Enregistre cette disposition du tableau de bord sous Réunion", "Garde cette page sous le nom Réunion",
    "Garde ce tableau de bord sous le nom Réunion", "Remets la page Réunion", "Remets la disposition Réunion du tableau de bord",
    "Affiche de nouveau la page Réunion du tableau de bord", "Supprime la page Réunion du tableau de bord",
    "Oublie la page de tableau de bord Réunion", "Renomme la page Réunion en Comité", "Save this dashboard layout as Meeting",
    "keep this dashboard as Meeting", "Show the Meeting dashboard page again", "Delete the Meeting dashboard page",
    # the window
    "Ouvre la fenêtre des panneaux", "Affiche le tableau de bord", "Ouvre l'onglet Relations de la fenêtre des panneaux",
    "Montre les relations entre les panneaux",
    # the buttons of the margin
    "Cache le bouton Zoom de la marge du panneau Sites", "Masque les boutons à côté du panneau Sites",
    "Hide the Flash button of the Sites panel"])
def test_what_set_module_does_with_the_page_is_offered_however_it_is_asked(text):
    """Follow-up of 27/12/2026: most of these brought create_widget alone, or nothing at all."""
    found = decide(text)
    assert found.skills == ("panel-design",) and "set_module" in found.tools, found


def test_the_pages_that_are_kept_are_read_and_an_icon_is_set_on_its_widget():
    for text in ("Quelles pages de tableau de bord sont enregistrées ?", "Montre-moi mes tableaux de bord enregistrés",
                 "List the saved dashboard pages"):
        assert decide(text).tools[0] == "describe_module", decide(text)
    for text in ("Change l'icône du widget des usages", "Mets une icône d'arbre au filtre spatial du panneau Sites",
                 "Change the icon of the Sites panel"):
        assert decide(text).tools[:2] == ("set_widget", "set_module"), decide(text)
    made = decide("Crée un panneau Sites et mets-le sur le tableau de bord")  # made first, then sent
    assert made.tools == ("create_module", "create_widget", "set_module") and made.skills == ("modules",), made


@pytest.mark.parametrize("text", [
    "Show the map on the dashboard of my Power BI", "Montre la carte dans mon tableau de bord Excel",
    "Mets-les sur le tableau de bord Power BI", "Enregistre cette page en PDF", "Supprime la page 2 de la mise en page",
    "Garde cette vue sous le nom Centre-ville", "Ajoute-le au tableau de bord", "Ne cache pas la carte du tableau de bord",
    "Ajoute un bouton par commune au panneau Sites", "Add a button for each district to the panel",
    "La marge d'erreur des mesures du panneau", "Montre les relations entre les couches",
    "Ouvre l'onglet Relations des propriétés du projet", "Mets une icône d'arbre sur la couche des arbres",
    "Make the labels larger", "Agrandis la carte", "Enlève les panneaux solaires de la carte"])
def test_another_page_another_button_and_another_icon_do_not_bring_the_tools_of_a_panel(text):
    found = decide(text)
    assert not {"panel_page", "pages_kept", "tile_sized", "panel_margin", "panel_icon", "panel_layout"} & set(found.why), found
    assert "set_module" not in found.tools or "custom_tabs" in found.why, found


def test_a_form_keeps_its_tools():
    for text in ("Organise les widgets du formulaire de la couche communes", "Mets les widgets du formulaire côte à côte"):
        assert {"set_form", "relations"} <= set(decide(text).tools), decide(text)


@pytest.mark.parametrize("text, skill", [
    ("Quel graphique choisir pour les types de commerces dans mon panneau ?", "panel-studio"),
    ("Which chart is best for the road types in my dashboard?", "panel-studio"),
    ("Quel graphique est le meilleur pour les usages dans ce panneau ?", "panel-studio"),
    ("Dans mon panneau, quel graphique choisir pour les usages ?", "panel-studio"),
    ("Quel graphique est adapté à la population dans mon tableau de bord ?", "panel-studio"),
    ("Quel graphique choisir pour mon panneau ?", "panel-studio"), ("Which charts for my dashboard?", "panel-studio"),
    # drawn in the thread, or a question on a chart that is there, or on the panels of a road
    ("Which chart is for the roads in my panel?", None), ("Quel graphique pour la population ?", None),
    ("Quel graphique du panneau Sites compte les maisons ?", None),
    ("Quel graphique choisir pour comparer les panneaux par commune ?", None),
    ("Which chart should I choose to show the panels by district?", None),
    ("Quel affichage pour les étiquettes de la carte du panneau ?", None),
])
def test_the_chart_that_suits_a_panel_is_advised_from_its_fields(text, skill):
    found = decide(text)
    assert found.skills == (() if skill is None else (skill,)), found


@pytest.mark.parametrize("text, skill", [
    ("Calcule la longueur de voirie communale par quartier", "local-government"),
    ("Find the areas without access to public facilities", "local-government"),
    ("Vérifie l'adressage de la commune", "local-government"),
    ("Analyse la desserte en transport en commun des quartiers", "mobility"),
    ("Analyse les accidents de la route des cinq dernières années", "mobility"),
    ("Count the road accidents by year and severity", "mobility"),
    ("Calcule la surface par culture sur les parcelles agricoles", "farming-forestry"),
    ("Trouve les parcelles de forêt à plus de 30 % de pente", "farming-forestry"),
    ("Calcule la surface disponible pour l'épandage", "farming-forestry"),
    ("Work out the area of each crop type per farm", "farming-forestry"),
    ("Analysiere die Haltestellen im öffentlichen Verkehr", "mobility"),
    ("Calcola la superficie delle particelle agricole", "farming-forestry"),
    ("Géocode mon tableau d'adresses", "geocoding"),
    ("Transforme ces adresses en points", "geocoding"),
    ("Geocode the addresses of the table clients", "geocoding"),
    ("Fais un géocodage inverse de mes points", "geocoding"),
    ("Geolocate my addresses from the CSV file", "geocoding"),
    ("Geocodifica las direcciones de la tabla", "geocoding"),
])
def test_three_trades_more_and_the_geocoding_of_a_table(text, skill):
    """27/12/2026: local authority services, mobility, farming and forestry, and the addresses of a table."""
    assert decide(text).skills == (skill,), decide(text)
    assert not decide(text, facts=po.Facts(posture="act")).skills


@pytest.mark.parametrize("text, skill", [
    ("Ajoute les arrêts de bus de Toulouse", "openstreetmap"),
    ("Colore les pistes cyclables en vert", "cartography"),
    ("Calcule des isochrones depuis les arrêts de bus", "network-analysis"),
    ("Fais un tableau de bord des accidents", "modules"),
    ("Vérifie le réseau d'eau sous la voirie", "water-networks"),
    # the older trades and methods come first
    ("Repère les points chauds des accidents", "spatial-statistics"),
    ("Calcule le nombre d'équipements publics pour 1000 habitants", "indicators"),
    ("Compte les équipements publics en zone inondable", "natural-risks"),
    # one address the user writes is for the geocoder alone, and words that only look like those of a trade
    ("Géocode l'adresse 12 rue de la Paix à Paris", ""),
    ("Zoom sur l'adresse de la mairie", ""),
    ("Cherche la table dont la colonne geocode_score est vide", ""),
    ("Filtre les forêts", ""),
    ("Check the random forest classification", ""),
    ("Crop the elevation to the study area and check it", ""),
    ("Cherche une photo du panneau solaire sur la ferme", ""),
])
def test_the_new_trades_give_way_to_what_the_request_asks(text, skill):
    assert decide(text).skills == ((skill,) if skill else ()), decide(text)
# --- two things of two natures asked one after the other: two skills (27/12/2026) ----------------------------------------

@pytest.mark.parametrize("text, skills", [
    ("étudie les couches FTTH et crée un panneau des PM", ("telecom-fiber", "panel-studio")),
    ("Study the FTTH layers and create a panel of the PM", ("telecom-fiber", "panel-studio")),
    ("zones humides sous l'emprise, puis un panneau pour les suivre", ("environment", "modules")),
    ("Analyse le réseau FTTH et fais un tableau de bord", ("telecom-fiber", "modules")),
    ("Identifie les zones inondables qui touchent les bâtiments, puis crée un panneau", ("natural-risks", "modules")),
    ("Repère les doublons et crée un tableau de bord", ("data-quality", "modules")),
    ("Ajoute les bâtiments de Toulouse depuis OSM puis crée un panneau", ("openstreetmap", "modules")),
    # the turn is read in the words as written, with their accents
    ("Ajoute les bâtiments depuis OSM, après quoi crée un panneau", ("openstreetmap", "modules")),
    ("Ajoute les bâtiments depuis OSM, puis construisons un tableau de bord", ("openstreetmap", "panel-studio")),
    # The study of a trade before the panels: the conversation joined alone until 27/12/2026
    ("Analyse mes données, surtout le réseau d'eau, et crée un tableau de bord", ("water-networks", "panel-studio")),
    ("Analyse les données du réseau d'eau, surtout les graphiques, et crée un tableau de bord",
     ("water-networks", "panel-studio")),
    ("Analyse les données du réseau d'eau et crée un tableau de bord, puis colore les communes",
     ("water-networks", "panel-studio")),
    ("Ajoute les bâtiments de Toulouse depuis OSM et colore-les par type", ("openstreetmap", "cartography")),
    ("Charge les écoles depuis data.gouv et mets-les en rouge", ("open-data", "cartography")),
])
def test_two_things_of_two_natures_join_both_skills_in_the_order_of_the_request(text, skills):
    offer = decide(text)
    if "OSM, puis construisons" in text:
        assert offer.tools[0] == "add_osm_features"  # what is asked first stays first
    assert offer.skills == skills
    assert [reason for reason in offer.why if reason.startswith("skill:")] == ["skill:" + name for name in skills]


@pytest.mark.parametrize("text, tools", [
    # A panel said with no verb still brings the tools that make it
    ("zones humides sous l'emprise, puis un panneau pour les suivre", ("create_module", "create_widget")),
    ("Ajoute les bâtiments de Toulouse depuis OSM puis crée un panneau",
     ("add_osm_features", "create_module", "create_widget")),
    ("Charge les écoles depuis data.gouv et mets-les en rouge", ("search_datasets", "set_layer_style")),
])
def test_two_skills_come_with_the_tools_of_both_within_the_budget(text, tools):
    offer = decide(text)
    assert set(tools) <= set(offer.tools)
    assert len(offer.tools) <= po.MAX_TOOLS and sum(tool_weight(HELD[name]) for name in offer.tools) <= po.MAX_CHARS


@pytest.mark.parametrize("text, skill", [
    # One thing asked, or two that one skill and the tools serve: as before
    ("Colore les communes par population.", "cartography"),
    ("crée un panneau et colore les communes", "modules"),
    ("Crée un panneau Zones avec une liste, puis relis-le", "modules"),
    ("Colore les communes par population puis fais une mise en page A3", "cartography"),
    ("Calcule un tampon de 100 m puis crée un panneau", "modules"),
    ("Analyse la couche de la zone tampon et crée un tableau de bord", "panel-studio"),
    ("Analyse le réseau d'eau puis fais une mise en page A3", "water-networks"),
    ("Ajoute les bâtiments depuis OSM puis réorganise mon panneau", "openstreetmap"),
    # The panel is there already, or is no panel of the dock
    ("Ajoute les bâtiments depuis OSM puis mets un compteur dans le panneau Sites", "openstreetmap"),
    ("Charge les écoles depuis OSM puis un panneau de signalisation", "openstreetmap"),
])
def test_what_asks_for_one_thing_still_joins_one_skill(text, skill):
    assert decide(text).skills == (skill,)


def test_two_skills_too_heavy_together_leave_the_first_alone(monkeypatch):
    text = "Ajoute les bâtiments de Toulouse depuis OSM puis crée un panneau"
    both = sum(po._joined_weight(name) for name in ("openstreetmap", "modules"))
    monkeypatch.setattr(po, "MAX_JOINED", both)
    assert decide(text).skills == ("openstreetmap", "modules")
    monkeypatch.setattr(po, "MAX_JOINED", both - 1)
    assert decide(text).skills == ("openstreetmap",)
    # The catalogues with a style are above the cap of the plugin
    monkeypatch.undo()
    assert decide("Cherche des données ouvertes sur les écoles, puis colore-les par type").skills == ("datasets",)


def test_a_skill_of_two_parts_keeps_to_the_conversation_the_mode_and_the_skills_offered():
    text = "zones humides sous l'emprise, puis un panneau pour les suivre"
    assert decide(text, loaded={"environment"}).skills == ()
    assert decide(text, facts=po.Facts(layers=1, posture="act")).skills == ()  # no vector layer for a panel
    assert decide(text, po.Facts(kinds=VECTOR.kinds, layers=2, posture=po.RESPOND)).skills == ()
    assert po.decide(text, VECTOR, HELD, skills={"modules"}, weigh=tool_weight).skills == ()
    assert decide("Ajoute les bâtiments depuis OSM puis crée un panneau", loaded={"modules"}).skills == ("openstreetmap",)


def test_two_skills_are_recorded_as_two_calls_of_the_same_turn():
    session = _session()
    session.add_user_text("Charge les écoles depuis OSM puis crée un panneau.", "state")
    pairs = session.preload_skills(("openstreetmap", "modules"),
                                   lambda name: json.dumps({"skill": name, "title": "t", "instructions": "x"}))
    assert [call.arguments["name"] for call, _result in pairs] == ["openstreetmap", "modules"]
    assert len({call.call_id for call, _result in pairs}) == 2
    assert [message.role for message in session.messages] == ["user", ROLE_ASSISTANT, "user"]


def test_a_request_of_many_turns_is_read_once():
    """``_two_parts`` reads the start of the request without reading its turns again (else 2 ** turns)."""
    assert decide("zones humides puis un panneau et " * 100).skills


# --- the six skills no word joined (27/12/2026) --------------------------------------------------------------------------

EXPERT = dict(HELD, run_pyqgis=TOOLS["run_pyqgis"]) if "run_pyqgis" in TOOLS else HELD


@pytest.mark.parametrize("text, skill", [
    ("Explique-moi l'interface de QGIS", "qgis-interface"),
    ("Where is this in the QGIS window?", "qgis-interface"),
    ("Quel fond de carte me conseilles-tu pour cette zone ?", "basemaps"),
    ("Which basemap should I use here?", "basemaps"),
    ("Il me faut un fond de carte hors ligne", "basemaps"),
    ("Aide-moi à configurer FilterMate", "configuration"),
    ("Set up FilterMate for large layers", "configuration"),
    ("Cherche un skill pour les réseaux de gaz", "find-skills"),
    ("Is there a skill for hydrology?", "find-skills"),
    ("Exécute ce code PyQGIS", "pyqgis"),
    ("Run a python script that counts features", "pyqgis"),
    ("Harmonise les styles et la mise en page de la carte", "designer"),
    ("Coordinate the styles, map themes and print layouts", "designer"),
    ("In the advanced Designer workspace, propose refined layer styles for this project.", "designer"),
])
def test_the_six_skills_are_joined_by_words_that_ask_for_them(text, skill):
    assert decide(text, held=EXPERT).skills == (skill,)


@pytest.mark.parametrize("text, skills", [
    # One precise action: its tool is enough, or another skill has the request
    ("Ouvre la table attributaire des routes", ()),
    ("Ajoute un fond de carte sombre", ()),
    ("Quels fonds de carte sont dans le projet ?", ()),
    ("Rends l'interface de FilterMate en anglais", ()),
    ("Configure les réglages d'export dans FilterMate", ("panels",)),
    ("Où sont mes skills ?", ()),
    ("Écris-moi un script PyQGIS qui compte les entités", ()),
    ("Fais une mise en page A3 avec un style cohérent", ("layouts",)),
    # A question: the style is not joined (as before), the advice on the basemap is
    ("Colore les communes par population, et quel fond de carte mettre ?", ("basemaps",)),
])
def test_the_words_near_the_six_skills_bring_what_they_brought(text, skills):
    assert decide(text, held=EXPERT).skills == skills
