"""The icon that suits a panel best, from its title and its widgets; independent of QGIS and Qt.

Asked by Simon on 22/12/2026: the panels the agent makes take the icon of their subject (« Parcelles » the parcel,
« Écoles » the school), not the icon every panel gets by default. The model may name an icon itself (create_module,
set_module); when it does not, ``panel_icon`` picks one: the words of its title, or when they name no subject, the
names of the layers and of the fields of its widgets (a layer counting twice a field), then the kind of its widgets.

Two tabs side by side never get the same drawing for want of looking (audit of 23/12/2026, B1): the panels made around
one layer all had its icon, three pins for « Lieux », « Note » and « Visites », and only the open tab says its name. The
first one keeps the icon of the subject; the next ones take the one of their first widget (a range, a chart, a record)
when the subject is ``taken`` by a tab already there (``siblings``).

A word matches a key when it is the key (keys of three letters or less, and those ending with $), with an s or an x or not,
or starts with it (the other keys: ``parcel`` matches parcelles, parcels). Accents and case are left out, and a name is cut at its separators and
its capitals (``nb_logements``, ``BatimentsRemarquables``). The keys are mostly French and English, with the most
common words of German, Spanish, Italian and Portuguese: the names of the layers are in the language of their data.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from . import model
from .icons import WORDS, shown_name

# By icon word (icons.WORDS), the start of the words that name its subject; a key ending with $ is a whole word only
# (« vent » is not « ventes », « bois » not « boisson »). The longest key that starts a word wins: « parking » before
# « park », « photovolta » before « photo ».
KEYS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    # follow_up and places before territory: « monument » before a building, « hydrant » before water
    ("fire", ("incendi", "fire", "feu", "feux", "pompier", "firefight", "sdis", "hydrant", "debroussaill",
              "wildfire")),
    ("flood", ("inond", "flood", "crue", "crues", "submersion", "ppri", "hochwasser", "inundac", "alluvion")),
    ("warning", ("risque", "risk", "danger", "hazard", "alerte", "alert", "accident", "securite", "safety", "seveso",
                 "pollu", "nuisance", "bruit", "noise", "incident", "sinistre", "gefahr", "riesgo", "rischio")),
    ("heritage", ("patrimoin", "heritage", "monument", "musee", "museum", "eglise", "church", "chateau", "castle",
                  "archeolog", "culturel", "cultural", "denkmal", "patrimonio", "museo", "chiesa", "iglesia")),
    ("school", ("ecole", "school", "college", "lycee", "universit", "educat", "enseignement", "scolair", "student",
                "eleve", "creche", "nursery", "schule", "escuela", "scuola", "escola")),
    ("health", ("sante", "health", "hopital", "hospital", "clinique", "clinic", "medecin", "medic", "doctor",
                "pharmac", "ehpad", "soins", "krankenhaus", "ospedal", "salud", "saude")),
    ("sport", ("sport", "stade", "stadium", "gymnase", "gymnas", "piscine", "swimming", "tennis", "football",
               "rugby", "golf")),
    ("food", ("restaura", "food", "aliment", "cafe", "cuisine", "boulanger", "bakery", "cantine", "repas")),
    ("tent", ("camping", "tent$", "tents", "tente", "tentes", "touris", "hebergement", "accommodation", "gite", "loisir",
              "leisure", "vacance", "holiday")),
    ("shop", ("commerc", "shop", "store", "magasin", "boutique", "retail", "supermarch", "mall", "geschaft",
              "tienda", "negozi", "loja")),
    ("industry", ("industri", "usine", "factory", "entreprise", "business", "icpe", "economi", "fabrik", "fabrica")),
    # networks
    ("solar", ("solair", "solar", "photovolta", "pv", "ensoleill", "irradian")),
    ("wind", ("eolien", "wind$", "winds", "turbine", "vent$", "vents")),
    ("power", ("electri", "power", "energ", "enedis", "rte", "hta", "htb", "substation", "transformat", "strom")),
    ("antenna", ("antenn", "antenna", "telecom", "fibre", "fiber", "ftth", "4g", "5g", "radio", "relais", "adsl",
                 "numerique", "mobile")),
    ("lamp", ("eclairage", "lighting", "lampadaire", "streetlight", "luminaire", "lamp", "lantern", "beleucht")),
    ("tap", ("potable", "aep", "robinet", "tap", "drinking", "adduction")),
    ("pipe", ("canalisation", "pipe", "assainiss", "sewer", "sewage", "egout", "gaz", "gas", "conduite", "abwasser")),
    ("waste", ("dechet", "waste", "ordure", "garbage", "recycl", "poubelle", "decharge", "dump", "abfall",
               "residuo", "rifiuti")),
    # travel
    ("parking", ("parking", "stationnement", "parkplatz", "aparcamiento", "parcheggi")),
    ("bike", ("velo", "bike", "cycl", "bicycl", "fahrrad", "bicicleta", "bici")),
    ("walk", ("pieton", "pedestrian", "walk", "randonn", "hiking", "trail", "sentier", "footpath",
              "wanderweg", "sendero", "sentiero")),
    ("train", ("train", "rail", "ferroviair", "railway", "gare$", "gares", "sncf", "tram$", "trams", "tramway", "metro$", "subway", "bahn",
               "ferrocarril", "ferrovi", "ferrovia")),
    ("bus", ("bus", "autobus", "transport", "arret$", "arrets", "stop$", "stops", "haltestelle")),
    ("truck", ("camion", "truck", "poids lourd", "freight", "fret", "logisti", "livraison", "delivery", "lkw")),
    ("route", ("itinera", "trajet", "trip$", "trips", "parcours", "journey", "navigation", "deplacement", "mobilit",
               "isochron", "accessib")),
    ("road", ("route", "road", "rue", "street", "voie", "voirie", "chaussee", "highway", "autoroute", "motorway",
              "carrefour", "intersection", "strasse", "calle", "strada", "rua", "carretera")),
    # nature
    ("river", ("riviere", "river", "cours$", "fleuve", "ruisseau", "stream", "canal", "watercourse", "fluss", "rio",
               "fiume")),
    ("water", ("eau", "water", "lac", "lake", "etang", "pond$", "ponds", "mare$", "mares", "hydro", "captage", "nappe", "aquifer", "mer",
               "sea", "ocean", "littoral", "coast", "bathymetr", "wasser", "agua", "acqua")),
    ("forest", ("foret", "forest", "bois$", "woods", "woodland", "sylvic", "boise", "wald", "bosque", "bosco",
                "floresta")),
    ("tree", ("arbre", "tree", "arbor", "baum", "arbol", "albero", "arvore")),
    ("crop", ("cultures", "culture", "crop", "agricol", "agricult", "farm", "ferme$", "fermes", "rpg", "ilot", "champ$", "champs",
              "vigne", "vineyard", "verger", "orchard", "cereal", "prairie", "meadow", "pasture",
              "landwirtschaft")),
    ("soil", ("sol", "soil", "pedolog", "geolog", "landcover", "couvert", "clc", "corine", "boden", "suelo",
              "suolo")),
    ("leaf", ("vegeta", "ecolog", "natura", "biodivers", "espece", "species", "faune", "fauna", "flore", "flora",
              "znieff", "environ", "green", "jardin", "garden", "espaces verts", "trame verte", "trame bleue", "parc$", "parcs", "park$", "parks")),
    # territory
    ("worksite", ("chantier", "worksite", "travaux", "permis", "roadworks", "baustelle", "obra", "cantiere")),
    ("relief", ("relief", "altitud", "elevation", "mnt", "dem", "dtm", "mns", "dsm", "pente", "slope", "contour",
                "courbe", "topograph", "montagne", "mountain", "hohe", "gelande")),
    ("zoning", ("zonage", "zoning", "plu", "plui", "zone", "zones", "scot", "urbanism", "landuse", "affectation",
                "flachennutzung")),
    ("parcel", ("parcel", "cadast", "plot", "plots", "foncier", "fonciere", "property", "propriet", "lot", "lots",
                "flurstuck", "catastro", "catasto", "particell")),
    ("boundary", ("limite", "boundar", "border", "frontier", "commune", "municipa", "metropol", "departement", "department",
                  "region", "admin", "iris", "canton", "epci", "intercommunal", "county", "district",
                  "arrondissement", "perimetre", "perimeter", "gemeinde", "municipio", "comune", "provinc")),
    ("house", ("maison", "house", "logement", "housing", "habitation", "residen", "dwelling", "home", "menage",
               "household", "wohn", "vivienda", "casa")),
    ("building", ("batiment", "bati", "building", "construction", "immeuble", "edifice", "gebaude", "edificio",
                  "edifici")),
    ("pin", ("adresse", "address", "poi", "lieu", "lieux", "localisation", "location", "geocod", "emplacement")),
    ("people", ("population", "people", "habitant", "demograph", "personne", "person", "citizen", "usager",
                "insee", "recensement", "census", "emploi", "employment", "social", "bevolkerung", "poblacion",
                "popolazione")),
    ("calendar", ("date", "dates", "calendar", "calendrier", "planning", "agenda", "echeance", "deadline", "annee",
                  "year", "mois$", "month", "periode", "period", "chronolog", "timeline", "evenement", "event")),
    ("survey", ("enquete", "survey", "inventair", "inventory", "releve", "observation", "questionnaire", "controle",
                "inspection", "audit", "diagnostic")),
    ("photo", ("photo", "picture", "camera", "media$", "medias", "video")),
    ("flag", ("objectif", "goal", "priorit", "flag", "milestone", "jalon", "mission", "action", "actions")),
    ("tag", ("categor", "classe", "classif", "tag", "tags", "label", "etiquette")),
    # what the panel does, when its subject said nothing
    ("history", ("historique", "history", "histori")),
    ("star", ("favori", "favorite", "favourite", "prefere")),
    ("chart_pie", ("camembert", "pie", "repartition", "proportion", "share")),
    ("chart_histogram", ("histogram",)),
    ("chart_bars", ("graph", "chart", "diagramm", "statist", "indicateur", "indicator", "dashboard", "kpi")),
    ("view_3d", ("3d",)),
    ("layer_cloud", ("nuage", "lidar", "cloud", "copc", "laz")),
    ("layer_raster", ("raster", "ortho", "satellite", "imagery", "image", "images")),
    ("map", ("carte", "map", "maps", "cartograph", "atlas", "karte", "mapa", "mappa")),
    ("styles", ("style", "symbolo", "symbol", "legende", "legend")),
    ("export", ("export", "telecharg", "download")),
    ("projection", ("projection", "crs", "srid", "epsg")),
    ("parameters", ("parametre", "parameter", "settings", "config", "reglage")),
    ("buffer_value", ("tampon", "buffer", "distance", "proximit", "voisin", "nearby")),
    ("link", ("lien", "liens", "relation", "link", "jointure", "join")),
    ("track", ("suivi", "track", "tracking", "monitor")),
    ("select", ("selection", "select")),
    ("zoom", ("zoom",)),
)

# When no word matched: the kind of the widgets (core/modules/kinds.py and its modules).
BY_KIND: Mapping[str, str] = {
    "chart": "chart_bars", "stat": "chart_columns", "summary": "chart_columns", "range": "widget_range",
    "values": "widget_values", "spatial": "geo_predicates", "cross": "geo_predicates", "map_choice": "map",
    "map_zone": "map", "zone_values": "zoning", "cloud_cut": "layer_cloud", "clicked_object": "identify",
    "similar_objects": "identify", "pick": "select", "period": "calendar", "record": "layer_table",
    "results": "layer_table",
}

# What a word of each place counts: the title says the subject, a layer its data, a field one of its parts.
TITLE, LAYER, FIELD = 4, 2, 1
SHORT = 3  # a key this long or shorter is a whole word (« sol » is not « solaire »)

_CAPITAL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SEPARATOR = re.compile(r"[^a-z0-9]+")
_RANK: Dict[str, int] = {icon: rank for rank, (icon, _keys) in enumerate(KEYS)}
_LONG: List[Tuple[str, str]] = []  # (key, icon word): keys of several words or longer than SHORT
_EXACT: Dict[str, str] = {}
for _icon, _keys in KEYS:
    for _key in _keys:
        if _key.endswith("$") or (" " not in _key and len(_key) <= SHORT):
            _EXACT.setdefault(_key.rstrip("$"), _icon)
        else:
            _LONG.append((_key, _icon))
_LONG.sort(key=lambda pair: -len(pair[0]))  # the longest key first: « cultures » before « cultur », « parking » before « park »


def words(text: Any) -> List[str]:
    """The words of ``text``, without accents nor case, cut at separators and capitals."""
    if not isinstance(text, str) or not text:
        return []
    spaced = _CAPITAL.sub(" ", text)
    plain = "".join(char for char in unicodedata.normalize("NFKD", spaced) if not unicodedata.combining(char))
    return [word for word in _SEPARATOR.split(plain.lower()) if word]


def _icon_of(word: str, following: str = "") -> Optional[str]:
    """The icon a word names (with the word after it, for a key of two words); None for none."""
    exact = _EXACT.get(word) or (_EXACT.get(word[:-1]) if word[-1:] in "sx" else None)
    if exact:
        return exact
    pair = f"{word} {following}" if following else ""
    for key, icon in _LONG:
        if (" " in key and pair.startswith(key)) or (" " not in key and word.startswith(key)):
            return icon
    return None


def scores(texts: Iterable[Tuple[Any, int]]) -> Dict[str, int]:
    """By icon word: its weight over ``texts`` (``(text, weight)``)."""
    found: Dict[str, int] = {}
    for text, weight in texts:
        said = words(text)
        for index, word in enumerate(said):
            icon = _icon_of(word, said[index + 1] if index + 1 < len(said) else "")
            if icon is not None:
                found[icon] = found.get(icon, 0) + weight
    return found


def best_word(texts: Iterable[Tuple[Any, int]]) -> Optional[str]:
    """The icon word ``texts`` name the most, the most precise subject between equals (the order of ``KEYS``:
    « Risque inondation » is a flood); None when they name none."""
    found = scores(texts)
    return min(found, key=lambda icon: (-found[icon], _RANK[icon])) if found else None


def siblings(modules: Sequence[Mapping[str, Any]], module_id: str = "", mate: str = "") -> Set[str]:
    """The icons the tabs beside the one of ``module_id`` show, as the grid draws them.

    A duo is one tab, with the icon of its panel above: the one below shows its icon on no tab, so it is no sibling, and
    has none itself. ``mate``: the panel ``module_id`` is about to open with, when they are not linked yet."""
    held = model.duos(modules)
    below = set(held.values()) | ({mate} if mate else set())
    if module_id in below:
        return set()
    return {shown_name(module["icon"]) for module in modules
            if module["id"] != module_id and module["id"] not in below and module.get("icon")}


def panel_icon(panel: Mapping[str, Any], default: Optional[str] = None, taken: Collection[str] = ()) -> Optional[str]:
    """The file of the icon that suits ``panel`` (``title`` and ``rows``, as core/modules/model.py keeps them), or
    ``default`` when neither its words nor its widgets say anything.

    ``taken``: the icons of the tabs beside it (``siblings``). The one of its subject when it is among them gives way
    to the one of its first widget whose icon is free; with none free, the subject keeps it."""
    rows = [row for row in panel.get("rows", ()) if isinstance(row, Mapping)]
    texts: List[Tuple[Any, int]] = []
    for row in rows:
        texts += [(row.get("layer_name"), LAYER), (row.get("field"), FIELD)]
        texts += [(target.get("layer_name"), FIELD) for target in row.get("targets", ()) or ()
                  if isinstance(target, Mapping)]
    # A subject in the title is the one the panel was named for: its widgets choose only for a title that says none
    word = best_word([(panel.get("title"), TITLE)]) or best_word(texts)
    kinds = [BY_KIND[row.get("kind")] for row in rows if row.get("kind") in BY_KIND]
    if word is None:
        word = max(kinds, key=lambda icon: (kinds.count(icon), -kinds.index(icon))) if kinds else None
    chosen = WORDS.get(word, default) if word is not None else default
    if chosen is not None and shown_name(chosen) in taken:
        chosen = next((WORDS[kind] for kind in kinds if WORDS.get(kind) and WORDS[kind] not in taken), chosen)
    return chosen


def title_icon(title: Any, default: Optional[str] = None) -> Optional[str]:
    """The file of the icon the words of ``title`` name, or ``default``."""
    word = best_word([(title, TITLE)])
    return WORDS.get(word, default) if word is not None else default


def word_of(name: Any) -> str:
    """The word the agent calls the icon ``name`` (a file), or "" for an icon it is not offered."""
    shown = shown_name(name) if isinstance(name, str) else ""
    return next((word for word, file in WORDS.items() if file == shown), "")


def check() -> Sequence[str]:
    """The keys naming an icon that is not offered: empty when the table is right (a test reads it)."""
    return [icon for icon, _keys in KEYS if icon not in WORDS] + [icon for icon in BY_KIND.values()
                                                                  if icon not in WORDS]
