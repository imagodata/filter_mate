# -*- coding: utf-8 -*-
"""What a request already brings with it: the tools and the instructions its words and the project call for.

Plain Python, no QGIS, no model. With the families on (core/agent/families.py) a request carries the core of the tools
and the model adds the others by use_tools or load_skill: one more request to the model, and the tools it adds
rewrite the cache of the provider from the tools on. 2026-11-29, measured on the cases of scripts/agent_eval.py: 54 %
of them paid that turn ("Ajoute les bâtiments de Toulouse", "Colore les communes par population" and "Mise en page A3
et export PDF" took 4 requests, 2 or 3 with the tools offered at once).

``decide`` reads the words of the request (French and English; for the tasks of several steps, German, Spanish, Italian
and Portuguese too: ``ELSEWHERE``), the state of the project and the mode, and says which tools to offer and which
skill to join (its instructions, as a ``load_skill`` already answered) before the first request of the model. The rule,
which the instructions of the chat say to the model in other words:

- **one tool**: the words of a single action offer its tool (``set_layer_style`` for "colore", ``group_layers`` for "range
  dans un groupe"); the model keeps use_tools for what the words did not tell;
- **a task of several steps** (adding data, a print layout, a chart, a terrain map, a form...): its skill is joined too,
  and the tools its words name. A skill brings the tools of its words, not all the tools it mentions: ``cartography`` names
  18,000 characters of tools, a request for a color needs one of them.

One skill is joined, two when the request asks for two things of two natures one after the other (``_two_parts``: the
study of a trade or data brought in, then a panel; data brought in, then its colours) and both fit ``MAX_JOINED``.

Sober on purpose. An ambiguous request, or one in a language the table does not know, offers and joins nothing: the
request goes as it did. Never more than ``MAX_TOOLS`` tools and ``MAX_CHARS`` characters of tools, nor a skill in the
mode that only answers or one already in the conversation. A tool offered stays offered (the next request starts like
this one: the cache of the service), and what is offered is never something the settings left out: ``decide`` chooses
among the tools still held back.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Collection, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from .example_prompts import CATALOG as _EXAMPLES, DATA as _BRINGS_DATA
from .postures import PROPOSE, RESPOND
from .served import escaped, length, skill_text
from .skills import SKILLS
from .tool_catalog import PROPOSE_PROCESSING_MAP, SEARCH_DATASETS, SHOW_SETTINGS_LINK

MAX_TOOLS = 7  # tools one request offers beforehand: the words of one task
MAX_CHARS = 8_000  # their weight in a request (``tool_weight``)
MAX_SKILLS = 2  # instructions joined to one request: the words join one, ``_two_parts`` alone adds the second
# Characters of the instructions of two skills joined together (``_joined_weight``). Measured on 27/12/2026: the pairs
# served weigh 12,300 to 16,450; above (the catalogues or the workflows with another), the first is joined alone and the
# model loads the other when it needs it.
MAX_JOINED = 16_500
MAX_TEXT = 4_000  # characters of the request the words are read in (the start says what is asked)
MIN_WORDS = 3  # a request of fewer words (a greeting, "oui") brings nothing


# 27/12/2026: the conversation kept as a skill (propose_skill): a verb that keeps or writes, the skill, and what it is
# made of said to be this conversation (« cette discussion », « ça », « ce qu'on vient de faire »). « Importe ce fichier
# comme skill », « un champ avec le métier en skill » are none; a question on it, or a refusal, neither (``_skill_asked``).
_VERB = (r"\b(?:enregistr(?:e|ez|es|er)|sauvegard(?:e|ez|er)|sauve[rz]?|garde[rz]?|conserv(?:e|ez|er)|memoris(?:e|ez|er)|"
         r"retiens|retenez|retenir|ajout(?:e|ez|er)|mets|mettez|mettre|transform(?:e|ez|er)|converti[sr]?|convertissez|"
         r"fais|faites|faire|cree[rz]?|ecris|ecrivez|ecrire|redig(?:e|ez|er)|export(?:e|ez|er)?|save|keep|turn|make|store|"
         r"record|write|create|remember|add|put)\b")
_A_SKILL = r"(?:(?:un|une|a|an|new|nouveau|nouvelle|reusable|reutilisable|my|mon) ){0,2}skills?\b"
_AS = r"\b(?:comme|en tant que|en|as|into)\b"
_THIS_TALK = (r"(?:(?:cette|notre|this|our|the|la|ma|my) (?:(?:whole|toute|derniere|last) )?(?:discussion|conversation|chat|"
              r"echange|methode|demarche|method|session|approach|workflow|facon de faire)\b"
              r"|ce qu'on (?:vient de faire|a fait)\b|ce que (?:nous venons de faire|nous avons fait|tu viens de faire|"
              r"tu as fait)\b|what (?:we|you)(?: have|'ve)?(?: just)? (?:did|done)\b)")
_IT = r"(?:ca|cela|tout ca|tout cela|this|that|it|all this|all that)\b"
_END = r"(?=\s*(?:$|[.,;:!?\n]|s'il\b|please\b|now\b|maintenant\b))"
_SKILL_KEPT = "|".join((
    # « enregistre cette discussion comme skill », « save this as a skill », « garde ça comme compétence »
    _VERB + r"(?:-(?:moi|nous))?(?: me| moi)? (?:" + _THIS_TALK + r"[^.;!?\n]{0,60}?" + _AS + r"|" + _IT
    + r" " + _AS + r") (?:" + _A_SKILL + r"|(?:(?:une?|a) )?competence\b)",
    # « la méthode des panneaux, garde-la comme skill », « fais-en un skill »
    _VERB + r"-(?:le|la|les) " + _AS + r" " + _A_SKILL,
    r"\b(?:fais|faites)-en " + _A_SKILL,
    # « enregistre comme skill la méthode », « save as a skill »
    _VERB + r" (?:comme|en tant que|as) " + _A_SKILL + r"(?: (?:" + _THIS_TALK + r"|" + _IT + r")|" + _END + r")",
    # « crée un skill à partir de cette discussion », « create a skill from what we just did »
    _VERB + r"(?:-(?:moi|nous))?(?: me| moi)? " + _A_SKILL + r"[^.;!?\n]{0,30}?\b(?:de|a partir de|depuis|d'apres|from|of|"
    r"out of|with|avec|about) (?:" + _THIS_TALK + r"|" + _IT + _END + r")",
    # « fais de cette conversation un skill », « make this a skill »
    _VERB + r"(?: (?:de|of))? (?:" + _THIS_TALK + r"|" + _IT + r") " + _A_SKILL,
    # « ajoute cette discussion à mes skills »
    _VERB + r" (?:" + _THIS_TALK + r"|" + _IT + r") (?:a|dans|to|in|into) (?:mes|my|les|the) skills\b",
))
_SKILL_KEPT_RE = re.compile(_SKILL_KEPT)
_SKILL_QUESTION = re.compile(
    r"^\W*(?:(?:et|and|alors|ok|so|mais|but)\W+)?(?:comment\b|how (?:do|can|could|would|to|does|should)\b|"
    r"ou (?:est|sont|se|puis|peut)\b|where\b|est-ce que(?! (?:tu|vous|t'))|(?:is|are|was|were|has|have|did|does)\b|"
    r"(?:do|can|could|may|should) i\b|puis-je\b|peut-on\b|est-il\b|a-t-il\b|pourquoi(?! (?:ne )?pas\b)|why(?! not\b)|"
    r"what happens\b|que se passe\b)")
_SKILL_ASKS_ALL_THE_SAME = re.compile(
    r"n'oubli\w* pas(?: de| d')?|don'?t forget to|do not forget to|pourquoi (?:ne )?pas|why not")
_SKILL_REFUSED = re.compile(r"(?:\bne\b|\bn'|\bpas\b|\bjamais\b|\bsans\b|\bdon't\b|\bdo not\b|\bnever\b|"
                            r"\bwithout\b)(?:\W*\w+){0,1}\W*$")
_SKILL_OF_A_FILE = re.compile(r"\b(?:fichier|file|markdown|champ|field|colonne|column)s?\b")


def _skill_asked(clean: str) -> Optional[Tuple[int, int]]:
    """Where ``clean`` asks for the conversation to be kept as a skill: from the verb to the end of its sentence, which
    is all about it; None for a question on it, a refusal, a file to convert."""
    for sentence in re.finditer(r"[^.;!?\n]+[.;!?\n]*", clean):
        text = sentence.group()
        found = _SKILL_KEPT_RE.search(text)
        if found is None or _SKILL_QUESTION.match(text):
            continue
        # the last verb that still reads so: « fais un tampon et enregistre ça comme skill » starts at « enregistre »
        for later in range(found.end() - 1, found.start(), -1):
            closer = _SKILL_KEPT_RE.match(text, later)
            if closer is not None:
                found = closer
                break
        before = _SKILL_ASKS_ALL_THE_SAME.sub(" ", text[:found.start()])
        if (_SKILL_REFUSED.search(before) or re.search(r"\b(?:pas|jamais)\b", found.group())
                or _SKILL_OF_A_FILE.search(found.group())):
            continue
        return sentence.start() + found.start(), sentence.end()
    return None


def plain(text: str) -> str:
    """``text`` as the table reads it: lower case, no accent, a plain apostrophe."""
    text = unicodedata.normalize("NFKD", text.replace("’", "'").replace("œ", "oe"))
    return "".join(char for char in text if not unicodedata.combining(char)).lower()


@dataclass(frozen=True)
class Facts:
    """What the project and the dock say besides the words."""

    kinds: FrozenSet[str] = frozenset()  # kinds of the layers of the project: vector, raster, point_cloud, ...
    layers: int = 0
    sources: FrozenSet[str] = frozenset()  # the ids of the data sources the user ticked
    posture: str = ""  # respond, propose, act, auto
    section: str = ""  # the section of the dock open under the agent: filtering, exporting, configuration, or ""
    prefers_osm: bool = True  # APP.OPTIONS.SOURCES.preferred_source is osm


@dataclass(frozen=True)
class Offer:
    """What to put in the first request: ``tools`` to offer, ``skills`` to join."""

    tools: Tuple[str, ...] = ()
    skills: Tuple[str, ...] = ()
    why: Tuple[str, ...] = ()  # the rules that spoke, for the log and the tests

    def __bool__(self) -> bool:
        return bool(self.tools or self.skills)


@dataclass(frozen=True)
class Rule:
    """The words of one action or one task, and what they bring.

    ``words``: a regular expression over the request as ``plain`` writes it; ``raw``: one over the request as written
    (a capital letter says a place). ``also``: it must match too. ``not_words``: it must not. ``tools``: what to offer.
    ``skill``: what to join (only when ``needs`` is met). ``needs``: what the project must hold for the skill to be
    joined: a layer (``layer``), a kind of layer (``vector``, ``raster``, ``point_cloud``) or a data source ticked
    (``source``); the tools of a point cloud filter are offered only with a point cloud. ``section``: a section of the
    dock; the words count only while it is open."""

    key: str
    words: str = ""
    tools: Tuple[str, ...] = ()
    skill: str = ""
    needs: str = ""
    raw: str = ""
    also: str = ""
    not_words: str = ""
    section: str = ""


def _r(key: str, words: str = "", tools: str = "", skill: str = "", needs: str = "", raw: str = "", also: str = "",
       not_words: str = "", section: str = "") -> Rule:
    return Rule(key, words, tuple(tools.split()), skill, needs, raw, also, not_words, section)


# A verb that adds data, and a layout noun, as the rules below use them.
_ADD = r"\b(?:ajout\w*|charg\w*|telecharg\w*|import\w*|affich\w*|recuper\w*|extrai\w*|montre\w*|mets|met|add|load|download|import|fetch|get|pull|show|bring|display|put)\b"
_BRING = r"\b(?:ajout\w*|charg\w*|telecharg\w*|import\w*|recuper\w*|add|load|download|import|fetch)\b"
_CATALOGUE = r"\b(?:data\.gouv|open ?data|donnees ouvertes|portail|portal|jeux? de donnees|datasets?|opendatasoft|ckan|catalogue)"
_SOURCE_SETTINGS = r"\b(?:coupe|desactiv\w*|autorise\w*|connecteur|connector)\b"
# What of a place no tag of OpenStreetMap says as well as the services and the catalogues the skill « open-data » tells
# of, and the rules that name one of those.
_OFFICIAL = (r"\b(?:parcel(?:le)?s?|cadastr\w*|departements?|communes?|arrondissements?|limites? administratives?|"
             r"administrative (?:boundar(?:y|ies)|limits?)|natura ?2000|population|images? satellites?|satellite images?)\b")
_OFFICIAL_RULES = ("service", "service_parcels", "open_data", "catalogue_lookup", "imagery", "elevation", "population",
                   "basemap")
_PROCESSING_HISTORY_WORDS = (
    r"\b(?:trace (?:de la couche|du traitement|du calcul|d'execution)|"
    r"historique (?:des traitements|processing)|compte[ -]rendu (?:du traitement|de traitement|d'execution)|"
    r"rapport(?: (?:markdown|json))? (?:du traitement|de traitement|du calcul|d'execution)|"
    r"processing (?:history|trace|report)|(?:trace|report) of (?:the |this )?processing run)\b"
)
_LAYOUT = r"\b(?:mises? en page|layouts?|composeur|composer|atlas|planches?)\b"
_BASEMAP = r"(?:fonds? de (?:cartes?|plan)|base ?maps?|background maps?)\b"
# A custom panel of the project, as the dock calls it. A panel of QGIS (layers, browser) or a section of FilterMate
# (AGENT, FILTERING...) is not one; "in the panel Zones" names one a widget goes to.
# Nor is a panel on a roof.
_PANEL = (r"(?<!solar )(?:panneau|panel)\b(?! (?:agent|filtering|exploring|exporting|configuration|des? couches|couches|"
          r"layers|navigateur|browser|de droite|de gauche|du bas|du haut|solaires?|photovoltai\w*))")
# A panel or a dashboard worked out with the user: a verb of design whose object is the panel itself (« concevoir un
# tableau de bord », « improve my dashboard »), not one of its parts (« personnalise le titre du panneau Sites ») nor a
# precise order that starts politely (« aide-moi à ajouter un curseur à mon panneau »): those stay with the skill of
# the panels. « panneau personnalisé » is the name of a custom panel, not an order to customise one.
_DESIGN = (r"(?:(?:que|quoi) mettre|what to put|concev\w*|concois|conception d\w*|design(?:ing|ons)?|imagin\w*|reflechi\w* (?:a|au|aux|sur)|"
           r"think(?:ing)? (?:about|through)|discut\w* (?:de|du|des)|discuss\w*|met\w* au point|mise au point (?:de|du|des)|"
           r"work(?:ing)? out|plan(?:ning)?|peaufin\w*|refin\w*|affin(?:e|er|ez|ons)|amelior\w*|improv\w*|repens\w*|"
           r"rethink\w*|revoir|revois|revoyons|revis(?:e|er|ez|ons)|(?<!panneau )(?<!panneaux )personnalis(?:e|er|ez|ons)|"
           r"customi[sz](?:e|ing)|travaill\w* (?:ensemble|avec moi) sur|work(?:ing)? (?:together|with me) on|"
           r"que mettrais-tu|qu'est-ce que tu mettrais|what (?:would|should|could) (?:you|i|we) put)")
# What may stand between the verb and the panel: its articles, « with me », « together »; nothing that names a part
_LINK = (r"(?:(?:un|une|des|du|de|le|la|les|mon|ma|mes|ce|cet|ces|notre|nos|a|au|aux|dans|sur|pour|avec moi|avec toi|"
         r"ensemble|moi|nous|encore|un peu|nouveaux?|meilleurs?|petits?|deux|trois|plusieurs|ce que|an|the|my|our|this|"
         r"these|some|in|on|into|about|for|with me|with you|together|me|us|new|better|what|small|two|three|several)\b\s*"
         r"|(?:d'|l')\s*)")
# A dashboard made in another program is none of the dock (« que mettre dans le tableau de bord Excel ? »)
_NOT_ELSEWHERE = r"(?!(?: (?:dans|sur|in|on|with))? (?:excel|power ?bi|grafana|looker)\b)"
_SEVERAL_PANELS = (r"(?<!solar )(?<!road )(?<!sign )(?:panneaux|panels)\b(?! (?:solaires?|photovoltai\w*|publicitaires?|"
                   r"de signalisation|routiers?|d'affichage|indicateurs?))")
_PANELS = (r"(?:" + _PANEL + r"|" + _SEVERAL_PANELS + r"|duos?\b|(?:dashboards?|tableaux?[ -]de[ -]bords?)\b"
           + _NOT_ELSEWHERE + r")")
_PANELS_OR_WIDGETS = r"(?:" + _PANELS + r"|widgets?\b)"
# The panel as it is named: its articles and what qualifies it (« un joli tableau de bord », « quelques panneaux »,
# « our first dashboard »). Follow-up of 26/12/2026: a closed list of words lost the conversation to the first adjective
# it did not hold, and any word at all took « une mise en page du tableau de bord » for a panel. French puts few words
# there: any word does, but one that names something else or starts a complement (``_OTHER_NOUN``). English puts nouns
# there too (« the layers panel », « the exhibition panels »): only words that qualify.
_OTHER_NOUN = (r"(?:de|du|des|d|a|au|aux|dans|sur|sous|pour|par|avec|sans|et|ou|puis|en|vers|depuis|comme|que|qui|un|une|le|la|"
               r"les|l|mon|ma|mes|ce|cet|cette|ces|notre|nos|votre|vos|pas|rien|aucun|est|sont|couches?|calques?|cartes?|"
               r"mises?|tables?|tableaux?|champs?|symboles?|icones?|pictos?|pictogrammes?|filtres?|styles?|fichiers?|images?|photos?|"
               r"legendes?|etiquettes?|titres?|onglets?|groupes?|listes?|graphiques?|camemberts?|histogrammes?|curseurs?|"
               r"compteurs?|widgets?|boutons?|formulaires?|exports?|copies?|zooms?|scripts?|types?|bilans?|points?|layers?|maps?|"
               r"exploring|filtering|exporting|configuration|agent|qgis)\b")
_QUALIFIES = (r"(?:simple|nice|new|first|second|third|next|last|small|big|large|little|tiny|short|long|good|great|better|best|"
              r"right|clean|clear|compact|custom|quick|basic|dynamic|specific|modern|pretty|cool|neat|smart|single|proper|"
              r"real|complete|full|whole|final|own|personal|professional|practical|operational|minimal|other|different|"
              r"separate|easy|tidy|elegant|relevant|efficient|really|very|well-\w+|\w{2,}(?:ful|ive|able|ible|ed))")
_NAMED_SO = (r"(?:(?:(?:une?|des|de|du|le|la|les|mon|ma|mes|ton|tes|ce|cet|ces|notre|nos|votre|vos|quelques|plusieurs|"
             r"certains|differents|divers|un ou plusieurs|deux|trois|quatre|\d{1,2})\s+|[dl]'){1,3}(?:(?!" + _OTHER_NOUN + r")[a-z][\w-]*\s+){0,2}"
             r"|(?:(?:an?|the|my|our|your|this|these|some|several|(?:a )?few|one or (?:more|two)|two|three|four|\d{1,2})\s+)"
             r"{0,2}(?:" + _QUALIFIES + r",?\s+){0,3})")
_TOGETHER = (r"\b" + _DESIGN + r"(?:-(?:moi|nous))?\s+" + _LINK + r"{0,12}" + _NAMED_SO + r"(?P<panel>" + _PANELS + r")",
             r"(?P<panel>" + _PANELS + r")[^.;!?\n]{0,60}?\b(?:ameliore|repense|revois|affine|peaufine|improve|rethink|refine)"
             r"[- ](?:le|la|les|it|them)\b")
# 26/12/2026 (the discussions of Simon, read in his profile): in 134 discussions the skill of the conversation was
# never joined. What he typed to be walked through went to the skill that builds at once (« Je veux que tu
# m'accompagnes dans la création de panels de duos »), and a dashboard asked after a reading of the project got the
# card of the ready-made ones, which knows nothing of the person. Four more ways to say the panels are worked out
# with the user, read in one clause each (``_WALKED``, ``_FOR_ME``, ``_READING``, ``_WHICH``):
# - the user asks to be walked through, or says « let's » (« accompagne-moi », « guide-moi », « construisons »,
#   « pas à pas »), with no part of a panel between the two (« guide-moi pour ajouter un curseur à mon panneau » is
#   an order);
# - the panels are to fit the person (« selon mes besoins », « adapté à mon métier », « sur mesure »);
# - the project or its data is read first and panels or widgets come from that reading (« analyse le projet et
#   propose-moi un tableau de bord », « quels widgets pour cette couche ? », « les bons widgets »). « Offer me duos of
#   panels for this project », with no reading asked, stays the card of propose_panels.
# Each is a pattern of its own: ``made`` is the verb that makes the panel (or the article of a panel only wanted),
# ``panel`` the panel. ``_worked_out`` reads what stands around them: a refusal, a panel that is there already, what
# the panel is to hold.
_LETS = (r"(?:construisons|creons|faisons|montons|elaborons|preparons|concevons|imaginons|batissons|"
         r"let(?:'s| us) (?:(?:\w{3,}ly|just|now|first) )?(?:build|create|make|set up|put together))")
_MAKING = (r"(?:cree\w*|creer|creation|creons|fai(?:s|t|re|tes|sons)|construi\w*|construction|mont(?:e|er|ez|ons)|"
           r"elabor\w*|realis\w*|conception|concev\w*|concoi\w*|mise en place|met\w* en place|batir|prepar\w*|propos\w*|"
           r"sugger\w*|recommand\w*|donne[rz]?|genere\w*|build\w*|creat\w*|mak(?:e|es|ing)|set(?:ting)? up|design\w*|"
           r"suggest\w*|recommend\w*|offer\w*|give|generat\w*)")
_HELPED = (r"(?:m'accompagn\w*|accompagn\w*[- ](?:moi|nous)|guide[rsz]?[- ](?:moi|nous)|(?:me|nous) guid\w*|"
           r"etre (?:guide|accompagne|aide)e?|un accompagnement|aide[rsz]?[- ](?:moi|nous)|(?:m'|nous )aide[rsz]?|"
           r"besoin (?:d'|de (?:ton |l'))aide|need (?:some |your )?help|help (?:me|us)(?: to)?|"
           r"walk me through|take me through|guide me)")
_WITH_ME = r"(?:avec moi|avec toi|avec (?:ton|votre) aide|ensemble|with me|with you|with your help|together)"
_STEPWISE = r"(?:pas a pas|etape par etape|step by step|one step at a time)"
_MINE = (r"(?:\b(?:selon|suivant|d'apres|en fonction de|adapte\w* a|pense\w* pour|(?:qui )?repond\w* a|(?:qui )?convien\w* a|"
         r"pour|based on|according to|tailored to|fitted to|suited to|adapted to|made for|for|(?:that )?(?:fit|suit|meet)s?)"
         r"\s+(?:mes|nos|mon|ma|notre|my|our)\s+"
         r"(?:besoins?|metiers?|usages?|activites?|travail|missions?|pratiques?|needs?|job|work|trade|use|role)\b"
         r"|\badapte\w* aux besoins\b|\bsur[- ]mesure\b|\b(?:tailor|custom)[- ]made\b|\bbespoke\b)")
# How it is made, said between the verb and the panel (« crée-moi rapidement, étape par étape, un tableau de bord »)
_HOW = (r"(?:(?:bien|vite|maintenant|d'abord|ensuite|enfin|donc|alors|juste|aussi|encore|un peu|tout de suite|au moins|moi|nous|"
        r"pour moi|pour nous|(?!document|batiment|departement)\w{3,}ment|now|then|just|first|also|at least|me|us|for me|for us|"
        r"quickly|please|" + _WITH_ME + r"|" + _STEPWISE + r"),?\s+)")
# ... and a panel still to be imagined (« propose-moi une idée de tableau de bord »)
_IDEA = (r"(?:(?:(?:une?|des|la|les|quelques|deux|trois|an?|the|some|two|three|few)\s+|l'){0,2}(?:idees?|propositions?|ebauches?|"
         r"maquettes?|esquisses?|organisation|structure|ideas?|drafts?|sketch|mock-?ups?|outline|proposals?)\s+"
         r"(?:(?:de|du|des|pour|of|for)\s+|d'))?")
# The object of the verb and nothing else: « faisons une mise en page A3 du tableau de bord » makes no panel. « À propos
# des panneaux », « en fait le panneau » are no verbs.
_VERB = r"\b(?:(?<!\ba )|(?=\w+(?:er|re)\b))(?<!\ben )" + _MAKING
_TO_IT = r"(?:-(?:moi|nous))?\s+" + _HOW + r"{0,4}" + _IDEA
_MADE = r"(?P<made>" + _VERB + r")" + _TO_IT + _NAMED_SO
_THE_PANEL = r"(?P<panel>" + _PANELS + r")"
# - walked through. Not a panel that is only resized or cut (« let's make the panel wider », « faisons deux panneaux
#   de celui-ci »)
_NOT_RESHAPED = (r"(?!\s+(?:wider|narrower|smaller|bigger|larger|taller|shorter|(?:plus|moins) (?:large|grand|petit|"
                 r"haut|etroit|compact)s?|de celui|de celle|a partir de celui|from (?:this|that|it)\b|out of))")
_I_WANT = r"(?:je (?:veux|voudrais|souhaite)|j'aimerais|i (?:want|need|would like)|i'd like)\s+"
_WE_WILL = r"(?:on va|nous allons|we(?:'re| are) going to|we(?:'ll| will))\s+"
_TOWARDS = (r"(?:" + _LINK + r"|" + _HOW + r"|(?:et|and|to|through|by|how|comment|savoir|que|je|on|the steps|les etapes)\b\s*)")
_WALKED = (
    r"\b(?P<made>" + _LETS + r")\s+(?:" + _LINK + r"|" + _HOW + r"){0,8}" + _NAMED_SO + _THE_PANEL + _NOT_RESHAPED,
    r"\b" + _HELPED + r"(?:\s*[:,]\s+" + _I_WANT + r"|\s+)(?:" + _LINK + r"|" + _HOW + r"){0,8}" + _NAMED_SO + _THE_PANEL
    + _NOT_RESHAPED,
    r"\b" + _HELPED + r"(?:\s*[:,]\s+(?:" + _I_WANT + r"|" + _WE_WILL + r")|\s+)" + _TOWARDS + r"{0,8}(?P<made>" + _MAKING
    + r")" + _TO_IT + _NAMED_SO + _THE_PANEL + _NOT_RESHAPED,
    r"(?P<made>" + _VERB + r")(?:-(?:moi|nous))?\s+" + _HOW + r"{0,2}(?:" + _WITH_ME + r"|" + _STEPWISE + r"),?\s+" + _HOW
    + r"{0,2}" + _NAMED_SO + _THE_PANEL,
    _MADE + _THE_PANEL + r"(?:\s+" + _WITH_ME + r"\b|[^.;!?\n]{0,40}?\b" + _STEPWISE + r"\b)",
    r"\b" + _STEPWISE + r"\b[,:]?\s+(?:comment )?" + _MADE + _THE_PANEL)
# - fitted to the person: a panel made or wanted (« un tableau de bord sur mesure »), not one only named (« remove
#   the custom-made panel »), nor one said of what it is (« which panel is for my work? »)
_OR_WANTED = (r"(?P<made>" + _VERB + _TO_IT + r"|\b(?:(?:quels?|which|what)\s+|(?=(?:une?|des|an?|some)\b)))" + _NAMED_SO
              + _THE_PANEL)
_NOT_THAT_IS = (r"(?!\s+(?:did|was|were|has|have|had|as-tu|avez-vous|(?:que |that )?(?:tu as|j'ai|vous avez|(?:you|i|we) "
                r"(?:made|built|created))|(?:est|sont|is|are) (?:pour|for|fait|made|reste)s?)\b)")
# The widgets left to choose, with the panel that is made (« un tableau de bord avec les bons widgets ») or on their
# own (« choisis les bons widgets pour cette couche »): « supprime les bons widgets » chooses nothing
_FITTED = (r"(?:adaptes?|appropries?|pertinents?|qui conviennent|that (?:fit|suit)|suited|fitted|appropriate|relevant)\b")
_WELL_CHOSEN = r"(?:(?:bons|meilleurs|right|best)\s+widgets?\b|widgets?\s+" + _FITTED + r")"
_FOR_ME = (
    _OR_WANTED + _NOT_THAT_IS + r"[^.;!?\n]{0,60}?(?:" + _MINE + r"|\b" + _WELL_CHOSEN + r")",
    _MINE + r"[^.;!?\n]{0,40}?" + _OR_WANTED,
    r"\b(?:" + _HELPED + r"\s+(?:(?:a|pour)\s+)?)?(?:chois\w*|choose|pick|select\w*)(?:-(?:moi|nous))?\s+" + _LINK + r"{0,6}"
    + _WELL_CHOSEN)
# - read first: the reading is an order (« the study of the data », « l'analyse des couches » are nouns) or said done
#   (« après avoir analysé le projet »), what is made of it is an order too (« la mise en place des panneaux » is not),
#   and the widget is not named with its kind (« fais un widget camembert » is a precise order). Said after the panel,
#   the reading is that of the project or of nothing named (« from the analysis layer », « d'après l'étude d'impact »
#   name a layer and a document).
_AN_ORDER = (r"(?<!\bthe )(?<!\ba )(?<!\ban )(?<!\bmy )(?<!\bour )(?<!\bthis )(?<!l')(?<!d')(?<!\bune )(?<!\bmon )"
             r"(?<!\bcette )(?<!\bof )(?<!\bde )")
_READ_FIRST = (r"(?:analys(?:e|es|er|ez|ons)|etudi(?:e|es|er|ez|ons)|examin(?:e|es|er|ez|ons)|inspect(?:e|es|er|ez)?|"
               r"parcour(?:s|ir|ez)|explore[rz]?|analy[sz]e|study(?! of\b)|go through|"
               r"fai(?:s|tes|re) une (?:analyse|etude|lecture)|(?:make|do|run) an? (?:analysis|study))")
# Only looked at: « regarde la couche des routes et crée un panneau Routes » points at a layer (``_only_pointed``)
_LOOKED_AT = (r"(?:regarde[rz]?|lis|lire|lisez|read|look (?:at|into)|check(?! (?:of|de|du|des)\b)|"
              r"verifie[rz]?(?! (?:que|si)\b| qu'))")
_OF_PROJECT = r"(?:projet|project|donnees|data|couches?|layers?)\b"
_READING = re.compile(
    r"\b" + _AN_ORDER + r"(?:(?P<looked>" + _LOOKED_AT + r")|" + _READ_FIRST + r")\b(?!\s*[,:]|\s+(?:pas|plus|jamais)\b)"
    r"[^.;:!?\n]{0,60}?\b(?P<what>" + _OF_PROJECT + r")"
    r"|\b(?:apres|after|having)\s+(?:(?:avoir|une|ton|an?|the|your)\s+|l')?(?:analy\w+|etudie|examine|lu|lecture|read(?:ing)?|"
    r"study(?:ing)?|studied|looking at)\b[^.;:!?\n]{0,40}?\b" + _OF_PROJECT)
_KIND = (r"(?:listes?|lists?|graphiques?|charts?|camemberts?|pie|histogramm\w*|histograms?|curseurs?|sliders?|"
         r"compteurs?|counts?|counters?|barres?|bars?|tables?)\b")
_NO_KIND = r"(?!\s+(?:(?:de type|en|of type|of kind)\s+)?" + _KIND + r")"
_THE = r"(?:(?:une?|la|le|les|ton|ta|tes|votre|vos|mon|ma|mes|ce|cette|ces|an?|the|your|my|this|these)\s+|l')?"
_THEN_MADE = re.compile(r"(?<!\bla )(?<!\bthe )" + _MADE + r"(?P<panel>" + _PANELS_OR_WIDGETS + r")" + _NO_KIND)
_READ_AFTER = (
    _MADE + r"(?P<panel>" + _PANELS_OR_WIDGETS + r")" + _NO_KIND + r"[^.;!?\n]{0,60}?\b(?:(?:apres|after|a partir de|d'apres|"
    r"from|based on)\s+|a partir d')(?:" + _THE + r"(?:analyse|analysis|etude|lecture|study)\b(?:(?:\s+\w+){0,2}?\s+(?:(?:du|de|des|"
    r"of)\s+|d')" + _THE + _OF_PROJECT + r"|\s*(?:$|[.,;!?]))|(?:reading|analy[sz]ing|studying|avoir (?:lu|"
    r"analyse|etudie))\s+" + _THE + _OF_PROJECT + r")",)
# - which widgets fit: asked of the data (« quels widgets pour mes données ? »), not of widgets that are there
#   (« which widgets are for the communes layer? », « quel widget sert pour filtrer ? ») nor of what to do with them
#   (« quels widgets puis-je supprimer pour alléger mon panneau ? »: said before what they are for, « quels widgets
#   pour voir les parcelles retirées ? » asks for a choice)
_WHAT_FOR = (r"(?:pour|for|fit|fits|suit|suits|conviennent|convient|adaptes?|recommand\w*|recommend\w*|conseill\w*|"
             r"choisir|choose)\b")
_WHICH_CHART = (r"\b(?:quel(?:le)?s?|which|what)\s+(?:est le |sont les |is the |are the )?(?:(?:types?|genres?|sortes?|kinds?) "
                r"(?:de |d'|of ))?(?:bons? |meilleure?s? |right |best )?(?:graphiques?|charts?|representations?|visuali[sz]ations?)\b")
_HELD_PANEL = r"\b(?:dans|sur|in|on|pour|for) (?:un |une |le |mon |ce |a |the |my |this )(?:[\w'-]+ )?(?:" + _PANEL + r"|(?:dashboard|tableau de bord)\b)"
_WHICH = (r"\b(?:quels?|which|what)\s+(?:sont les |are the |(?:types?|genres?|kinds?) (?:de|of) )?"
          r"(?:bons |meilleurs |right |best )?widgets?\b"
          r"(?! (?:does|do (?!you\b)|a|as|ont|has|have|y a|il y a|existe\w*|exist\w*|are (?:in|on|there|used|for)|"
          r"sont (?:dans|sur)|ser[tv]\w*|serves?)\b)(?![^.;!?\n]*\b(?:formulaires?|saisie|forms?|mnt|dem|rasters?|"
          r"nuages?|lidar)\b)(?!(?: (?!" + _WHAT_FOR + r")[\w'-]+){0,8}? (?:supprim\w*|retir\w*|enlev\w*|efface\w*|remov\w*|"
          r"delet\w*|drop)\b)[^.;!?\n]{0,60}?\b" + _WHAT_FOR,
          # 27/12/2026: the same of a chart, when it is said to be for a panel (« quel graphique choisir pour les types
          # de commerces dans mon panneau ? »): alone, a chart is drawn in the thread
          _WHICH_CHART + r"(?! (?:du|de|des|d'|of|in|on|dans|sur|has|have|a|ser[tv]\w*|"
          r"(?:is|est)(?! (?:the |le |la )?(?:best|better|right|good|bon(?:ne)?|meilleure?|mieux|adapte\w*|suited)\b))\b)"
          r"[^.;!?\n]{0,60}?(?:\b" + _WHAT_FOR + r"|\b(?:adapte\w* (?:a|au|aux)|suited to)\b)[^.;!?\n]{0,60}?" + _HELD_PANEL,
          _WHICH_CHART + r" (?=(?:pour|for) )" + _HELD_PANEL,
          _HELD_PANEL + r"[^.;!?\n]{0,20}?,? " + _WHICH_CHART + r"[^.;!?\n]{0,40}?\b" + _WHAT_FOR)
_DESIGNED_RE = tuple(re.compile(way) for way in _TOGETHER)
_FITTING_RE = tuple(re.compile(way) for way in _WALKED + _FOR_ME + _READ_AFTER + _WHICH)
# What is asked not to be done (« pas besoin de m'aider à faire un tableau de bord », « I don't want you to help me
# build one », « au lieu de créer un tableau de bord »), read just before the words: a negation, then only words that
# lead from it to them. « Je ne sais pas quoi mettre dans mon panneau », « je n'arrive pas à concevoir » ask for help.
_REFUSED = re.compile(
    r"(?:(?<!sais )(?<!sait )(?<!arrive )(?<!peux )(?<!peut )(?<!pouvez )(?<!pourrais )(?<!pourquoi ne )(?<!vois )(?<!pas a )"
    r"\bpas\b|\b(?:veux|veut|voulons|faut|ai|avons) plus\b|\b(?:jamais|sans|inutile|au lieu|plutot que?|"
    r"(?:arrete|cesse|evite)[rsz]?|never|without|instead|rather than|stop|avoid|no need|no longer)\b|"
    r"\baucune? (?:besoin|envie)\b|(?<!why )\bnot\b|\b(?:do|does|did|wo|should|would)n't\b)"
    r"(?:\s*\b(?:besoin|la peine|envie|necessaire|utile|question|que|tu|vous|on|de|a|me|moi|nous|te|essay\w*|essaie\w*|"
    r"cherche\w*|etre|you|to|me|us|want|need\w*|asked|ask|for|of|a|an|try|trying|have|having|like|wish|" + _MAKING + r")\b|\s*\b[dmnlt]'|"
    r"\s*\bqu'){0,8}\s*$")
# A panel that is there: made already (« j'ai fait un panneau pour mon travail, renomme-le »), or opened, closed,
# taken away. Read just before the verb that makes it, or its article.
_THERE_IS = re.compile(
    r"(?:\b(?:j'ai|tu as|as-tu|il a|elle a|on a|avons|avez|ont|y a|voici|voila|c'est|(?:i|we|you)(?: already)? ha(?:ve|d)|"
    r"(?:i|we|you)'ve|has|there(?:'s| is| are))(?: (?:deja|already|bien|just))?(?: (?:fait|cree|construit|monte|prepare|made|built|"
    r"created|got))?|\b(?:i|we|you) (?:made|built|created)|"
    r"\b(?:ouvr|ferm|supprim|retir|enlev|efface|copi|renomm|cach|masqu|export|imprim|open|clos|delet|remov|hid|renam|print)\w*)"
    r"\s+$")
# The rules that say more of a panel than « work it out with me »: where one speaks, the four ways do not (« découpe mon
# panneau en deux selon mes besoins » is split, « faisons un panneau pour le MNT » reads a raster, « relis mon tableau de
# bord, est-il adapté à mon métier ? » is a review)
_MORE_PRECISE = frozenset({"panel_split", "panel_coverage", "panel_review"})
# 26/12/2026: a panel read as it stands and judged before anything changes (describe_module, skills/panel-review):
# « relis mon panneau », « what's wrong with my dashboard ». A verb that reads or judges with the panel for its object,
# not one of design (« revois », « améliore » stay with panel-studio) nor a word that only looks like one (« les sites
# critiques dans le panneau », « un état critique panneau par panneau », « évalue la surface des panneaux »): the
# panel follows the verb with its article.
# Follow-up of 26/12/2026: the few words French puts before the noun (« mon nouveau panneau », « mes deux panneaux »);
# the name of the panel comes after it.
_BEFORE_NOUN = (r"(?:(?:nouveaux?|nouvel|premiers?|derniers?|anciens?|autres?|petits?|grands?|deux|trois|quatre|cinq|"
                r"six|\d{1,2})\s+)?")
_DET_FR = (r"(?:(?:(?:tous |toutes )?(?:le|la|les|mon|ma|mes|ce|cet|cette|ces|notre|nos|votre|vos|un|une)\s+|l')"
           + _BEFORE_NOUN + r")")
# Review of the correction (26/12/2026): any word before « panel » made a review of « the exploring panel », « the
# photovoltaic panels », « the wind farm panels », and took their skill. The name of the panel stands there only after
# a possessive (« my Sites panel », « my “Sites” panel »: two words at most); after any article, « custom » alone.
_QUOTE, _UNQUOTE = r"(?:[\"“”„«»']\s?)?", r"(?:\s?[\"“”„«»'])?"
_DET_EN = (r"(?:(?:all (?:of )?)?(?:my|our)\s+(?:(?!(?:and|or|then|of|in|on|for|to|with|from|at|by|is|are|solar|"
           r"photovoltaic|pv|wind|farm|electrical|traffic|road|sign|roof)\b)" + _QUOTE + r"[\w-]+" + _UNQUOTE
           + r"\s+){0,2}"
           r"|(?:(?:all (?:of )?)?(?:the|your|this|that|these|a|an)\s+|all\s+)(?:custom\s+)?)")
_JUDGE_VERB = (r"(?:reli(?:s|t|sez)|relire|critique[rz]?|audite[rz]?|evalue[rz]?|evaluate|passe[rz]? en revue|review|"
               r"assess)(?:-(?:moi|nous))?")
# « Relis bien mon panneau », « review my panel carefully » said before it
_JUDGE_HOW = r"(?:\s+(?:bien|vite|attentivement|soigneusement|rapidement|donc|d'abord|encore|aussi|carefully|quickly|briefly|first|again))?"
# The same asked with a word that already holds the « of »: the article may be in it (« que penses-tu du panneau »)
_JUDGE_OF = (r"(?:(?:qu'est-ce qui|ce qui) (?:ne va pas|cloche) (?:dans|avec|sur)|what(?:'s| is) wrong (?:with|in)|"
             r"que (?:penses-tu|pensez-vous) (?:de|du|des)|qu'est-ce que (?:tu penses|vous pensez) (?:de|du|des)|"
             r"(?:tu penses|vous pensez) quoi (?:de|du|des)|(?:ton|votre|un) avis sur|what do you think (?:of|about)|"
             r"your (?:opinion|thoughts|take) (?:on|of|about)|(?:any )?(?:feedback|thoughts) on|"
             r"(?:fais|fait|faire|faites)(?:-moi)? (?:la |une )?(?:revue|relecture|critique) (?:de|du|des)|"
             r"(?:un|an) audit (?:de|du|des|of)|que (?:changerais-tu|changeriez-vous) (?:a|au|aux|dans)|"
             r"qu'ameliore(?:rais-tu|riez-vous) (?:a|au|aux|dans)|what would you (?:improve|change) (?:in|on|about))")
# ... and said after the panel (« Mon panneau Sites : qu'en penses-tu ? »). What is wrong « with » something else is
# not said of the panel (« ce qui ne va pas avec la couche communes »).
_JUDGED = (r"(?:qu'en (?:penses-tu|pensez-vous)|(?:tu en penses|vous en pensez) quoi|"
           r"qu'est-ce que (?:tu en penses|vous en pensez)|(?:ton|votre) avis\b|what do you think|"
           r"your (?:opinion|thoughts)|any thoughts|"
           r"(?:qu'est-ce qui|ce qui) (?:ne va pas|cloche)(?! (?:avec|dans|sur) )|what(?:'s| is) wrong(?! (?:with|in) )|"
           r"que changerais-tu|qu'ameliorerais-tu|what would you (?:improve|change)|"
           r"(?:relis|relisez|critique|critiquez|audite|evalue)-(?:le|la|les)\b|(?:review|assess|critique) (?:it|this|them)\b)")
_REVIEWED = (r"(?:\b" + _JUDGE_VERB + _JUDGE_HOW + r"\s+(?:" + _DET_FR + r"|" + _DET_EN + r")" + _PANELS
             + r"|\b" + _JUDGE_OF + r"\s+(?:" + _DET_FR + r"|" + _DET_EN + r")?" + _PANELS
             + r"|" + _PANELS + r"[^.;!?\n]{0,60}?\b(?P<judged>" + _JUDGED + r"))")
_REVIEWED_RE = re.compile(_REVIEWED)
# The same of a panel or a widget its menu named before the words (``NAMED``): « Panneau « Sites » (m1) : qu'en
# penses-tu ? » has no other word for it. The words of the user are then nothing but the judgment, of « it » at most:
# « relis la table des parcelles et corrige les codes » after the name of a widget is an order of its own.
# Follow-up of 26/12/2026: said as one says it (« relis-le stp », « donne-moi ton avis », « peux-tu le relire ? »,
# « review it and tell me what to fix », « tu en penses quoi ? »), all of them read as an order to change the panel
# before. In pieces: who is asked, the judgment, of what (« it », or an id typed: « Relis m1.w3 »), where, what is to
# come of it, the politeness. Nothing else: an order that holds a word that judges is still an order.
_ASKS = (r"(?:peux-tu|pouvez-vous|tu peux|vous pouvez|can you|could you|please|stp|svp|merci de|dis-moi|dites-moi|"
         r"donne-moi|donnez-moi|fais-moi|faites-moi|tell me|give me)")
_ASK_FIRST = r"(?:" + _ASKS + r"\s+)?"
_AN_ID = r"m[1-9]\d{0,3}(?:\.w[1-9]\d{0,3})?"
_ITSELF = (r"(?:it|this|that|them|ca|cela|ceci|le|la|les|" + _AN_ID + r"(?:(?:\s*,\s*|\s+(?:et|and)\s+)" + _AN_ID + r"){0,5}|"
           r"(?:ce|cet|cette|le|la|this|the|that)\s+(?:panneau|widget|panel|onglet|tab|graphique|chart|liste|list))")
_JUDGMENT = (r"(?:(?:(?:le|la|les)\s+)?" + _JUDGE_VERB + r"(?:-(?:le|la|les))?|qu'en (?:penses-tu|pensez-vous)|"
             r"que (?:penses-tu|pensez-vous)|qu'est-ce que (?:tu en penses|vous en pensez|tu penses|vous pensez)|"
             r"(?:tu en penses|vous en pensez|tu penses|vous pensez) quoi|(?:ton|votre|un) avis|what do you think|"
             r"your (?:opinion|thoughts)|(?:any )?(?:feedback|thoughts)|(?:qu'est-ce qui|ce qui) (?:ne va pas|cloche)|"
             r"what(?:'s| is) wrong|que (?:changerais-tu|changeriez-vous)|qu'ameliore(?:rais-tu|riez-vous)|"
             r"what would you (?:improve|change)|une? (?:revue|relecture|critique)|a review)")
_REVIEW_ALONE = re.compile(
    r"^\W*" + _ASK_FIRST + _JUDGMENT
    + r"(?:\s+(?:(?:de|du|dans|avec|sur|with|in|of|about|on)\s+)?" + _ITSELF + r")?"
    r"(?:\s+(?:ici|here|la-dessus|en premier|d'abord|first))?"
    r"(?:\s*,?\s*(?:(?:et|and)\s+)?(?:dis-moi|dites-moi|tell me)\s+(?:quoi|ce qu'il faut|what to|what (?:i|we) should)"
    r"\s+(?:changer|corriger|ameliorer|change|fix|improve))?"
    r"(?:\s*,?\s*(?:sans rien (?:changer|modifier|toucher)|ne (?:change|modifie|touche) rien|change nothing|"
    r"(?:don't|do not) change anything|without changing (?:anything|it)))?"
    r"(?:\s*,?\s*(?:stp|svp|s'il te plait|s'il vous plait|please|merci|thanks|thank you))?\W*$")
# Follow-up of 26/12/2026: what stands before the words that judge and asks for nothing. What was done (« J'ai coloré
# les communes, maintenant relis mon panneau »), what is finished, what is felt (« Trop de widgets : relis mon
# panneau »), where (« Dans mon panneau Sites, dis-moi ce qui cloche »: the panel and its name, two words at most):
# the review is then all that is asked, and speaks first. One clause, no comma in it: « J'ai ajouté une couche,
# colore-la et relis mon panneau » asks first.
_SAID = r"[^.;!?\n,:]{0,200}"
_STATED = (r"(?:(?:j'ai|je viens d[e']|on a|nous avons|i have|i've|i just|we have|we've)\s+(?!besoin|envie|to\b|need)"
           + _SAID + r"|" + _SAID + r"\b(?:est|sont|is|are) (?:fini|termine|pret|fait|done|finished|ready)" + _SAID
           + r"|(?:trop de|too many|too much)\b" + _SAID
           + r"|(?:dans|sur|pour|in|on|for|about)\s+(?:" + _DET_FR + r"|" + _DET_EN + r")" + _PANELS + r"(?:\s+[^\s.;!?,:]+){0,2})")
_ONLY_STATED = re.compile(r"^\W*" + _STATED + r"\W*(?:(?:maintenant|now|puis|ensuite|then|et|and|donc|so|alors)\W+)?"
                          r"(?:" + _ASKS + r"\s*)?\W*$")
# Follow-up of 26/12/2026: a panel of QGIS or of the world (a sign, a board on a road) is no custom panel. Read of
# the panel the words judge, not of the whole request: « Relis mon panneau Sites, il compte les panneaux
# d'information » is a review, and so is that of a panel named « Panneaux électoraux ». What is the user's own is
# custom whatever follows it (« mon panneau de chantiers », « my panel of the roads »).
_PANELS_RE = re.compile(_PANELS)
_OF_QGIS = re.compile(r"\b(?:layers?|browser|processing|toolbox)\s+$")
_OF_THE_WORLD = re.compile(r"\s+(?:electora\w*|d'information|d'entree|de chantiers?\b|lumineux|along\b|"
                           r"of the (?:wind|solar|road|farm|street|city|town)s?\b)")
_OWN = re.compile(r"\b(?:mon|ma|mes|notre|nos|my|our)\s+(?:[^\s.;!?,:]+\s+){0,2}$")
# What a panel is to hold, said with it: a precise order, built at once
# (review of 26/12/2026: said after a colon too, « un panneau Sites : une liste des communes et un curseur »; and
# « avec les bons widgets », « with widgets that fit » name no part: they ask for the choice)
# Follow-up of 26/12/2026: read after the panel that is asked for, not anywhere in the request (« J'ai une couche : une
# liste de sites. Aide-moi à concevoir un tableau de bord »), and after a colon only as the list of its parts: one of
# the first three things named there is a widget. What is wrong (« la liste est trop longue »), a question (« quelles
# listes ? », « liste ou graphique »), a limit (« trois widgets maximum ») leave it to be worked out.
_NOT_A_PART = (r"(?:est|sont|is|are|ne|n'\w+|pas|trop|too|moins|maximum|max|ou|or|au plus|at most|no more|reste\w*|plus (?:haut|bas|"
               r"grand|petit|court|long)\w*|je|j'\w+|i|we|il|elle|it|pose\w*|ask|dis|tell|quel\w*|which|what|comment|how|"
               r"faut\w*|should|maybe|peut-etre|retir\w*|enlev\w*|remove)\b")
_PART = r"(?:" + _KIND + r"|(?:nombre|number)\b|widgets?\b(?! " + _FITTED + r"))"
_PANEL_CONTENT = re.compile(
    r"[^.;!?\n]{0,80}?\b(?:(?:avec|with)(?! (?:moi|toi|nous|vous|me|you|us)\b)|contenant|containing|qui (?:montre|affiche|liste|"
    r"compte)|that (?:shows|lists|counts))\b[^.;!?\n]{0,40}\b(?:listes?|lists?|graphiques?|charts?|camemberts?|pie|"
    r"histogramm\w*|histograms?|curseurs?|sliders?|compteurs?|counts?|(?<!bons )(?<!meilleurs )(?<!right )(?<!best )widgets?"
    r"(?! " + _FITTED + r"))\b"
    r"|[^.;:!?\n]{0,80}:\s*(?![^.;!\n]{0,200}\?)(?:(?:(?!\b" + _NOT_A_PART + r")[^.;:,!?\n]){1,40}(?:,\s*|\s(?:et|and|puis|then)\s+))"
    r"{0,2}(?:(?:d'abord|first|puis|then|juste|just)\s+)?(?:(?:le|la|les|mon|ma|mes|the|my)\s+" + _PART + r"(?!(?: [\w'-]+){0,6}? "
    + _NOT_A_PART + r")|(?:(?:une?|des|deux|trois|\d{1,2}|an?|some|two|three)\s+){0,2}" + _PART + r"(?!(?: [\w'-]+)? "
    + _NOT_A_PART + r"))")
# 27/12/2026: how the panels that are there are laid out (skills/panel-design): asked in these words, a request brought
# no skill at all (« quelle disposition pour mon panneau ? », « passe le panneau Sites en lignes ») or the one that makes
# panels. The layout itself named; a verb that arranges a panel or its widgets (« range les widgets du panneau », not « a
# range widget », nor « range les couches »); the order of the widgets; cards or rows; side by side; what is wrong with
# it; where it opens, or where one of its widgets goes.
# Its review (260 requests played): said of any panel and read alone, these words took a dashboard to make (« Crée un
# tableau de bord avec deux graphiques côte à côte »), a review, a form, a print and the panels of a road from the skill
# that knows them. The panel is one of the user (one alone, or « mes panneaux »), and ``_layout_place`` reads what
# stands around the words. The review of that correction (516 requests played) found that it took too much back: « propose
# une meilleure disposition » made a panel, « n'ajoute rien » added a widget, and EXPORTING was an export.
_THOSE = r"(?:tou(?:s|tes) |all )?(?:les?|la|mes|mon|ma|ces?|cet|cette|nos|notre|leurs?|the|my|these|this|our|its)\s+"
_ONE_PANEL = (r"(?:" + _PANEL + r"|\bduos?\b|\b(?:dashboards?|tableaux? de bords?)\b" + _NOT_ELSEWHERE
              + r"|\b(?:mes|nos|ces|my|our|these)(?: [\w'-]+)? " + _SEVERAL_PANELS + r")")
_NAME_OF_IT = r"(?:(?!(?:du|de|des|dans|et|ou|of|in|on|and|or|la|les|the|pour|for)\b)[\w'-]+ ){0,2}?"  # « my Sites panel »
_THAT_PANEL = r"(?:" + _THOSE + _NAME_OF_IT + _PANEL + r"|" + _THOSE + _NAME_OF_IT + r"(?:duos?|dashboards?|tableaux? de bords?)\b|" \
    + r"\b(?:mes|nos|ces|my|our|these)(?: [\w'-]+)? " + _SEVERAL_PANELS + r")"
_ITS_NAME = r"(?: (?!(?:et|and|puis|then|make|rend\w*|que|qui|that|en|in|as|to|into)\b)[^\s.;:!?,]+){0,4}?"  # « le panneau Sites (m1) »
_LAID_OUT = (r"(?:disposition|agencement|arrangement|(?<!print )(?<!page )(?<!the )layout(?! manager)|(?<=the )layout(?= (?:of|for)\b))\b"
             # of the widgets or of the panel, not « des arbres dans le tableau de bord »
             r"(?! (?:des?|du|d'|of) (?!(?:(?:la|l'|the|my|this|these|mon|mes|ma|ce|ces|cet|cette|nos|notre|our|both|deux|two) ?)*(?:[\w'-]+ )?"
             r"(?:widgets?|panneaux?|panels?|duos?|tableaux? de bords?|dashboards?|graphiques?|charts?|chiffres?|figures?|"
             r"elements?|docks?|filtermate)\b))")
_ARRANGES = (r"\b(?:reorganis(?:e|es|er|ez|iez|ons|ing)|reorgani[sz](?:e|ing)|reagenc\w+|agenc(?:e|es|er|ez|ons)|reordonn(?:e|es|er|ez|ons)|"
             r"rearrang(?:e|es|er|ez|eons|ing)|reorder(?:ing)?|organi[sz](?:e|es|er|ez|ons|ing)|(?<!je )(?<!nous )dispos(?:e|es|er|ez|ons)|"
             r"rang(?:e|es|er|ez|eons)|tidy(?: up)?|clean up|lay(?:ing)? out|arrang(?:e|er|ez|ing))(?:-(?:moi|nous))?"
             r"(?: (?:mieux|bien|autrement|better|juste|just|seulement|only))?")
_PUTS = (r"\b(?:mets?|mettre|mettez|remets?|plac(?:e|er|ez)|deplac(?:e|er|ez)|pass(?:e|er|ez)|remont(?:e|er|ez)|descend(?:s|re|ez)?|"
         r"put|place|move|bring)(?:-(?:moi|nous))? ")
_SHOWS_AS = (r"\b(?:mets?|mettre|mettez|remets?|pass(?:e|er|ez)|affich\w*|montr\w*|present\w*|bascul\w*|chang\w*|switch|put|show|"
             r"display|set|turn|veux|voudrais|aimerais|prefere|want|prefer|like)(?:-(?:moi|nous))? ")
_AS_ROWS = (r"(?:en|in|as|to|into) (?:a )?(?:lignes|rangees|groupes|cartes|rows|groups|cards|duo)\b"
            r"(?! (?:de|des|par|of|by|with (?:the|all)|sur|on)\b)")
_BESIDE = r"\b(?:cote a cote|side by side)\b"
_WHERE = (r"\b(?:en haut|en bas|tout en haut|au debut|en premier|en dernier|en tete|(?:to|at) the (?:top|bottom)|first|last|"
          r"(?:au[- ]dessus|en dessous|sous|avant|apres|above|below|under|before|after)(?! (?:de |d'|of )?(?:\w+ )?"
          # a threshold, not a place
          r"(?:\d|(?:la |the )?(?:moyenne|mediane|average|mean|median|seuil|threshold)\b|(?:\w+ )?(?:cents?|mille|hundred|thousand)\b))"
          r"(?! (?:de |du |d'|of )?(?:le |ce |the |this )?(?:panneau|panel|dock)\b))\b")
_PART_SHOWN = r"(?:" + _KIND + r"|(?:chiffres?|figures?|totaux|total|choix|choice)\b(?! de la carte)|widgets?\b)"
_WIDGET_PART = r"(?:" + _PART_SHOWN + r"|(?:carte|card)\b(?! de (?:la carte|chaleur|densite|situation|fond|base)\b))"
_THEN_ALONE = r"(?=\s*(?:[.,;!?]|$|(?:et|and|puis|then|mais|but)\b))"  # nothing more is said of it
# 27/12/2026: the dashboard page of the panels window (set_module, ``dashboard``): a panel sent there or brought back, one
# of its tiles, the map among them. Not « crée un tableau de bord », nor « ajoute un graphique au tableau de bord ».
# One of another program is not it (« on the dashboard of my Power BI »).
_THE_PAGE = (r"(?:la page |the page )?(?:du |de |des |of )?(?:le |mon |the |my )?(?:tableau de bord|dashboard)\b(?: page\b)?"
             r"(?!(?: (?:dans|sur|de|of|in|on|with))?(?: (?:le|mon|notre|the|my|our))? (?:excel|power ?bi|grafana|looker)\b)")
_ON_PAGE = r"(?:(?:sur|dans|vers|on|onto|to|in|into) |au )" + _THE_PAGE
_OFF_PAGE = r"(?:(?:hors|out)(?: de| of)? |from |off )?" + _THE_PAGE
_ARRANGED = "|".join((
    r"\b(?:(?:chang\w*|amelior\w*|modifi\w*|revoi[rs]|improve) (?:la |l'|the )?)?" + _LAID_OUT + r"[^.;:!?\n]{0,40}?(?:" + _ONE_PANEL + r"|\bwidgets?\b)",
    _ONE_PANEL + r"[^.;:!?\n]{0,30}?\b(?:disposition|agencement|arrangement)\b",
    _ONE_PANEL + r"(?:'s)? (?:layout|arrangement)\b",
    r"\b(?:mise en page|organisation|presentation) (?:du |de (?:mon|ma|mes|ce|ces|la|notre) )" + _NAME_OF_IT + _ONE_PANEL,
    r"\bmet(?:s|tre|tez|tons)? en page " + _THAT_PANEL,
    _ARRANGES + r"(?:-(?:le|la|les)\b| (?:it|them)\b|\s+(?:" + _THAT_PANEL + r"|" + _THOSE + r"(?:(?!(?:couches?|layers?|fichiers?|files?|groupes?|et|and|puis|then|"
    r"pour|to|dans|in|into)\b)[\w'-]+\s+){0,3}?" + _PART_SHOWN + r"))",
    r"(?:\b(?:chang\w*|modifi\w*|invers\w*|revoi[rs]|swap) (?:l'|the ))?\b"
    r"(?:ordre|order) (?:des|de mes|de ces|of (?:the|my|its|these)) (?:widgets|graphiques|charts|chiffres|figures)\b|\bwidgets? order\b|"
    r"\b(?:quel|which|what) (?:ordre|order)\b[^.;:!?\n]{0,40}?\bwidgets?\b",
    _SHOWS_AS + _THAT_PANEL + _ITS_NAME + r" " + _AS_ROWS,
    _SHOWS_AS + _AS_ROWS + r" " + _THAT_PANEL,
    _SHOWS_AS + _THOSE + r"widgets\b[^.;:!?,\n]{0,30}? " + _AS_ROWS,
    _SHOWS_AS[:-1] + r"(?:-(?:le|la)| it) " + _AS_ROWS,
    _BESIDE + r"(?:(?!\b(?:couches?|layers?|cartes|maps?|vues?|views?)\b)[^.;:!?\n]){0,40}?(?:\bwidgets?\b|" + _ONE_PANEL + r")",
    r"\b" + _WIDGET_PART + r"[^.;:!?\n]{0,40}?" + _BESIDE,
    r"\b(?:mes|les|ces|my|the|these)? ?(?:deux |two |both )" + _SEVERAL_PANELS + r"[^.;:!?\n]{0,20}?" + _BESIDE,
    _PUTS + r"(?:mes|les|ces|my|the|these) " + _SEVERAL_PANELS + r"[^.;:!?,\n]{0,40}?" + _BESIDE,
    # no panel said: only a widget is folded, comes first or last, or is put beside another
    r"(?P<alone>" + _PUTS + _THOSE + r"(?:deux |trois |two |three )?" + _PART_SHOWN + r" (?:cote a cote|side by side|en premier|"
    r"en dernier|first|last)\b" + _THEN_ALONE + r"|\b(?:repli(?:e|er|ez)|depli(?:e|er|ez)|fold|unfold|collapse) " + _THOSE
    + r"(?:[^\s.;:!?,]+ ){0,2}?" + _PART_SHOWN + r")",
    r"\b(?:rend(?:s|re|ez)?|make|keep|gard(?:e|er|ez)) " + _THAT_PANEL + _ITS_NAME + r" (?:plus|more) compacte?s?\b",
    r"(?P<untidy>" + _THAT_PANEL + _ITS_NAME + r" (?:mal (?:agence|range|organise|dispose|presente)e?s?|en desordre|en vrac|"
    r"clutter\w*|messy|untidy|(?:badly|poorly) (?:laid out|arranged|organi[sz]ed)))\b",
    # where it opens: above a section of the dock, or at an end of its stack
    r"(?:" + _PUTS + r"|\b(?:ouvr(?:e|ir|ez)|open|dock|veux|voudrais|want) )" + _THAT_PANEL + r"[^.;:!?,\n]{0,40}? (?:au[- ]dessus|en dessous|sous|above|below|under) "
    r"(?:de |d'|of )?(?:la |the )?(?:section )?(?:filtering|exploring|exporting)\b",
    r"(?:" + _PUTS + r"|\b(?:ouvr(?:e|ir|ez)|open) )" + _THAT_PANEL + _ITS_NAME + r" (?:(?:au[- ]dessus|en dessous|sous|above|below|under) "
    r"(?:de |d'|of )?(?:l'|la |the )?(?:agent|section \w+|panneau \w+|panel \w+|celui \w+)\b|"
    r"(?:tout )?(?:en haut|en bas|(?:at|to) the (?:top|bottom))(?: (?:du dock|de la pile|de filtermate|of the dock|of the stack|"
    r"of filtermate))?" + _THEN_ALONE + r")",
    # where one of its widgets goes, and what is folded (the panel said in the same sentence: ``_layout_place``)
    _PUTS + _THOSE + r"(?:[^\s.;:!?,]+ ){0,2}?" + _WIDGET_PART + r"[^.;:!?\n]{0,40}?" + _WHERE,
    r"\b(?:repli(?:e|er|ez)|depli(?:e|er|ez)|fold|unfold|collapse) " + _THOSE + r"(?:[^\s.;:!?,]+ ){0,2}?" + _WIDGET_PART,
    r"(?:" + _PUTS + r"|\b(?:ajout(?:e|er|ez)|envo(?:ie|yer|yez)|affich(?:e|er|ez)|montr(?:e|er|ez)|add|send|show)(?:-(?:moi|nous))? )(?:"
    + _THAT_PANEL + r"(?<!tableau de bord)(?<!dashboard)" + _ITS_NAME + r"|la carte|the map) " + _ON_PAGE,
    r"\b(?:retir(?:e|er|ez)|enlev(?:e|er|ez)|sor(?:s|tir|tez)|ot(?:e|er|ez)|remove|take|bring) " + _THAT_PANEL
    + r"(?<!tableau de bord)(?<!dashboard)" + _ITS_NAME + r" " + _OFF_PAGE,
    r"\b(?:tuiles?|tiles?)\b[^.;:!?,\n]{0,40}? (?:" + _ON_PAGE + r"|" + _THE_PAGE + r")",
))
# Follow-up of 27/12/2026: what else is said of that page, whose words name no panel (« take it off the dashboard ») or
# nothing but the page: several panels sent there, the map taken out, a tile sized, the page kept under a name, shown
# again, renamed or forgotten, and the window with its tab Relations. « Ajoute-le au tableau de bord » stays with the
# widgets: a chart of the conversation goes there too.
_DO = r"(?<!\bne )(?<!\bn')(?<!\bnot )(?<!\bdon't )\b"
_TO_US = r"(?:-(?:moi|nous)| me| us)? "
_IT = r"(?:-(?:le|la|les)| it| them)"
_KEPT_PAGE = r"(?:page|disposition|agencement|arrangement|(?:dashboard|page) layout)\b"
_SHORT = r"[^.;:!?,\n]{0,40}?"
_TILE = (r"(?:graphiques?|charts?|histogramm\w*|histograms?|camemberts?|listes?|lists?|curseurs?|sliders?|compteurs?|counters?|"
         r"chiffres?|figures?|totaux|total|widgets?|tuiles?|tiles?)\b")
_SIZES = r"(?:agrandi\w*|elargi\w*|retreci\w*|redimension\w*|redui[st]\w*|enlarge|widen|shrink|resize)"
_PAGE_SET = "|".join((
    # panels said together, « them », the map
    _DO + r"(?:mets?|mettre|mettez|place[rz]?|envo(?:ie|yer|yez)|affiche[rz]?|put|place|send|move|show)(?:" + _IT + r" |" + _TO_US
    + r"(?:tou(?:s|tes) |all (?:of )?|both )?(?:les|mes|ces|the|my|these) (?:[\w'-]+ )?" + _SEVERAL_PANELS + _SHORT + r" )" + _ON_PAGE,
    _DO + r"(?:retire[rz]?|enleve[rz]?|sor(?:s|tir|tez)|ote[rz]?|remove|take|bring)(?:" + _IT + r" |" + _TO_US
    + r"(?:tou(?:s|tes) |all (?:of )?|both )?(?:les|mes|ces|the|my|these) (?:[\w'-]+ )?" + _SEVERAL_PANELS + _SHORT + r" |"
    + _TO_US + r"(?:la carte|the map) )" + _OFF_PAGE,
    _DO + r"(?:masque[rz]?|cache[rz]?|hide)(?: la carte| the map) (?:" + _ON_PAGE + r"|" + _OFF_PAGE + r")",
    # a tile: its size, and its side of the page
    _DO + _SIZES + r"(?: (?:le|la|les|mon|ma|mes|the|my))? (?:[^\s.;:!?,]+ ){0,2}?(?:" + _TILE + r"|carte\b|map\b)" + _SHORT + r" "
    + r"(?:" + _ON_PAGE + r"|" + _THE_PAGE + r")",
    _PUTS + _THOSE + r"(?:[^\s.;:!?,]+ ){0,2}?(?:" + _TILE + r"|carte\b|map\b)" + _SHORT + r" (?:a (?:droite|gauche)|en (?:haut|bas)|"
    r"(?:to|at|on) the (?:right|left|top|bottom))\b" + _SHORT + r" (?:" + _ON_PAGE + r"|" + _THE_PAGE + r")",
    # the page kept under a name, and what is done with the pages kept
    _DO + r"(?:garde[rz]?|enregistre[rz]?|sauvegarde[rz]?|memorise[rz]?|save|keep|store)" + _TO_US + r"(?:cet(?:te)?|ce|la|l'|ma|mon|this|the|my) ?"
    r"(?:(?:" + _KEPT_PAGE + r"|" + _THE_PAGE + r")" + _SHORT + r" (?:sous|as|comme|under)\b(?! (?:elle|il|it is|an? )\b)|"
    + _KEPT_PAGE + r" " + _THE_PAGE + r")",
    _DO + r"(?:affiche[rz]?|montre[rz]?|ouvr(?:e|ir|ez)|applique[rz]?|utilise[rz]?|reprend\w*|supprime[rz]?|efface[rz]?|show|display|open|"
    r"apply|use|restore|delete|remove)" + _TO_US + r"(?:de nouveau )?(?:la|l'|ma|mes|les|the|my) ?(?:" + _SHORT + _KEPT_PAGE + _SHORT
    + r" " + _THE_PAGE + r"|[^.;:!?,\n]{0,30}?\bdashboard page\b)",
    _DO + r"(?:remets?|remettre|remettez|reaffiche[rz]?|rappelle[rz]?|oublie[rz]?|renomme[rz]?|bring back|recall|restore|forget|rename)" + _TO_US
    + r"(?:la|l'|ma|the|my) ?(?:[\w'-]+ ){0,2}?" + _KEPT_PAGE + r"(?! (?:\d|suivante|precedente|d'accueil|de l'atlas))",
    r"\bshow (?:the |my )?(?:[\w'-]+ ){1,3}?page again\b",
    # the window, and its tab Relations (not that of the properties of the project)
    _DO + r"(?:ouvr(?:e|ir|ez)|affiche[rz]?|montre[rz]?|open|show|display)" + _TO_US + r"(?:la fenetre des panneaux|(?:the|my) panels'? window|"
    r"(?:le |mon |the |my )" + _THE_PAGE + _THEN_ALONE + r")",
    r"\b(?:onglet|carte|vue) (?:des )?relations\b(?! (?:des? |du )(?:proprietes|projet|couches?))",
    r"\brelations (?:tab|map|view)\b(?! (?:of|in) the (?:project|layer))",
    r"\brelations? (?:entre|between|de|des|of) (?:(?:les|mes|ces|the|my|these|nos|our|deux|two) ){0,2}(?:" + _SEVERAL_PANELS + r"|widgets\b)",
))
# On paper, in a file: another page
_ON_PAPER = r"\b(?:pdf|png|jpe?g|svg|csv|excel|atlas|imprim\w*|print\w*|mises? en page|(?:in|on|of) (?:the|my|a) (?:print )?layout|formulaires?)\b"
_PAGES_KEPT = (r"\b(?:tableaux? de bords?|dashboards?|pages|dispositions)\b" + _SHORT + r"\b(?:enregistre|garde|sauvegarde|memorise)e?s?\b|"
               r"\b(?:saved|kept) (?:dashboards?|pages)\b|\b(?:dashboards?|dashboard pages) (?:(?:are|have been|i have|i) )?(?:saved|kept)\b")
# A widget said to be larger or smaller, no page named: its height in its panel, or its tile
_TILE_SIZED = (_DO + r"(?:make|rend(?:s|re|ez)?) " + _THOSE + r"(?:[^\s.;:!?,]+ ){0,2}?" + _TILE + r"(?: [^\s.;:!?,]+){0,3}? "
               r"(?:larger|bigger|wider|taller|smaller|narrower|shorter|plus (?:grand|large|haut|petit|etroit)\w*)\b(?! (?:than|que)\b)|"
               + _DO + _SIZES + r" " + _THOSE + r"(?:[^\s.;:!?,]+ ){0,2}?" + _TILE)
# The buttons beside a panel (``margin``): those there are, not one made to choose with (« ajoute un bouton par usage au panneau »)
_MARGIN = (_DO + r"(?:masque[rz]?|cache[rz]?|retire[rz]?|enleve[rz]?|affiche[rz]?|montre[rz]?|remets?|remettre|hide|show|remove|bring back)" + _TO_US
           + r"(?:le|la|les|ses|tous les|the|all the|its) (?:[\w'-]+ ){0,2}?(?:boutons?|buttons?)\b[^.;:!?\n]{0,40}?\b(?:marge|margin|" + _PANELS + r")|"
           r"\b(?:marge|margin)\b(?! (?:d'erreur|of error))" + _SHORT + r" " + _PANELS + r"|" + _PANELS + r"(?:'s)? margin\b")
_ICON = (_DO + r"(?:chang\w*|mets?|mettre|mettez|donne[rz]?|remplace[rz]?|retire[rz]?|enleve[rz]?|choisi\w*|set|give|put|use|replace|remove|pick)\b"
         r"[^.;:!?,\n]{0,40}?\b(?:icones?|icons?)\b" + _SHORT + r"\b(?:widgets?\b|filtres? spatia\w+|spatial filters?\b|" + _PANELS + r")|"
         + _DO + r"(?:chang\w*|donne[rz]?|set|give|replace)\b[^.;:!?,\n]{0,40}?\b(?:widgets?|spatial filters?|" + _PANELS + r")(?:'s)?"
         r"[^.;:!?,\n]{0,30}?\b(?:icones?|icons?)\b")
_ARRANGED_RE = re.compile(_ARRANGED)
_ROW_ID = re.compile(r"\b(m\d+)\.(w\d+)\b")
# What stands around the words of a layout and says they are not one. In the same sentence before them: a panel or a
# widget is made (« crée un tableau de bord avec… côte à côte »); done already, it is there (« j'ai ajouté un
# graphique, réorganise le panneau »). In the same clause: what is printed or exported, a refusal.
_SOME = r"(?:un|une|des|deux|trois|quatre|plusieurs|quelques|an?|two|three|some|several|\d+)\b"
_MADE_BEFORE = re.compile(
    r"\b(?:(?:cree[rsz]?|creons|creation|construi\w*|fabriqu\w*|genere\w*|generate|concev\w*|concois|elabor\w*|realis\w*|compos\w*|"
    r"ajout\w*|insere\w*|create|build|design|add|insert)\b(?! (?:rien|nothing|no|aucune?|anything)\b)|"
    r"(?:fai(?:s|re|tes|sons)|prepar\w*|propos\w*|sugger\w*|suggest|donne[rz]?|give|make|produce|start|open|ouvr\w*|lance[rz]?|mont(?:e|er|ez|ons)|"
    r"met\w* en place|set up|put together|veux|voudrais|aimerais|want|need|like|faut)(?:[- ](?:moi|nous|me|us))? " + _SOME + r"|"
    r"(?:fai(?:s|re|tes|sons)|make|build)\b[^.;:!?,\n]{0,40}?" + _PANELS + r")")
# ... and what says of these words that nothing is made there: refused, or done already
_NOT_MADE = re.compile(r"(?:\b(?:sans|without|ne|don't|do not|not|j'ai|as|(?:m'|l'|nous )a|avons|avez|ont|viens de|vient de|venons de|"
                       r"panneaux?|panels?|widgets?|graphiques?|charts?|chiffres?|listes?|dashboards?|bord) |\bn'|\bd')$")
# A panel that is new or named with no verb: « deux graphiques côte à côte dans un nouveau panneau », « Un panneau pour les
# écoles avec deux graphiques côte à côte »
_NEW_PANEL = re.compile(r"(?<!\ble )(?<!\bmon )(?<!\bce )(?<!\bthe )(?<!\bmy )(?<!\bthis )\b(?:nouveau|nouvel|new) (?:[\w'-]+ )?" + _PANELS
                        + r"|^\W*" + _SOME + r" (?:[\w'-]+ ){0,2}?" + _PANELS)
_LAYOUT_MADE = re.compile(r"^\S+(?:[- ](?:moi|nous|me|us))? (?:une?|an?) (?:[\w'-]+ ){0,2}$")  # « propose une meilleure (disposition) »
_AFTERWARDS = re.compile(r"\b(?:puis|ensuite|then|apres quoi|et apres|afterwards)\b")
_FORM_WORDS = re.compile(r"\b(?:formulaires?|saisie|forms?(?! of (?:cards?|rows?|groups?)\b)|entry form|(?:tables?|fiches?) attributaires?|"
                         r"(?:editeur|table|fenetre) d'attributs|attributes? (?:dialogs?|editor|tables?))\b")
_NOT_ON_SCREEN = re.compile(r"\b(?:imprim\w*|print\w*|pdf|csv|export(?!ing\b)\w*|planches?|atlas|excel|(?:de la|dans (?:une?|la)) mise en page|"
                            r"page a\d|a[0-5]|trier|tri(?:e|ez)|sort|by name|par nom)\b")
_NOT_TOUCHED = re.compile(r"\b(?:sans|without|n'|ne|don't|do not|not|pas)\b[^.;:!?,\n]{0,25}$")
# « Je n'aime pas la disposition de mon panneau » is a complaint, and « sans rien supprimer réorganise… » refuses the
# deletion alone: an order follows it
_COMPLAINT = re.compile(r"\b(?:aim\w*|plai\w*|convien\w*|satisf\w*|content\w*|like|love|happy|bonne?|clair\w*|lisible\w*|right|good)\b")
_ONLY_WITHOUT = re.compile(r"\b(?:sans|without)\b(?: [\w'-]+){0,2}? (?:[\w'-]{2,}(?:er|ir|re|ing))\b")
_INFINITIVE = re.compile(r"[\w'-]+(?:er|ir|re|ing)\b")
_ON_A_ROOF = re.compile(r"\b(?:sur|on) (?:le|la|ce|cette|mon|ma|the|my|this) (?:toits?|toitures?|roofs?|rooftops?)\b")
_OTHER_PANEL_BEFORE = re.compile(r"\b(?:bookmarks?|legend|messages?|log|styling|statistics|overview|undo|python|results?)\s+$")
_OTHER_PANEL_AFTER = re.compile(r"\s+(?:layers?\b|(?:de(?: la)?|des|d'|du) ?(?:legendes?|signets?|traitements?|outils?|messages?|"
                                r"journal|styles?|statistiques|couches?|calques?)\b|explorateur\b|boite a outils\b|python\b|apercu\b|traitements?\b|processing\b|bookmarks?\b|of contents\b)")
_IN_PANEL = r"\b(?:(?:dans|sur|in|into|to|on|of|du|de) (?:le |mon |ce |the |my |this )?|au )" + _PANEL
_WIDGET_OR_PANEL = r"\b(?:widgets?|curseurs?|sliders?|" + _PANEL + r")"
_COVERAGE = (r"\b(?:rasters?|mnt|dem|orthophotos?|photos? aeriennes?|aerial (?:photos?|images?|imagery)|"
             r"images? (?:satellites?|aeriennes?)|satellite (?:images?|imagery)|nuages? de points|point clouds?|lidar|pixels?|"
             r"resumes? statistiques?|statistical summar(?:y|ies)|tableau de statistiques|table of statistics)\b")
# A widget changed (set_widget, 23/12/2026): « change mon widget », « change le titre du widget », « turn this widget
# into a pie chart ». The words between the verb and « widget » say neither another clause (« et », « and »), nor a
# widget made (« into a widget », « crée », « new »), nor one shown (« turn on »): read in the words themselves, a
# request that also says them elsewhere keeps its other tools (third review of set_widget).
_BEFORE_WIDGET = (r"(?: (?!(?:et|and|puis|then|pour|to|into|en|on|off|new|nouve\w*|cree\w*|creat\w*|ajout\w*|add\w*"
                  r"|fai\w*|make|build)\b)[\w.']+){0,5}? widgets?\b")
# A widget remade: what keeps a panel on a raster from being read as a widget to make there (``panel_coverage``)
_WIDGET_REMADE = (r"\b(?:chang|modifi|renomm|renam|transform|edit|updat|remplac|replac|turn|met\w* a jour)\w*"
                  + _BEFORE_WIDGET)
# 26/12/2026: and a widget shown another way or moved among those of its panel (core/modules/row_look.py): « replie
# le widget des usages », « cache le nom du widget », « move the count widget to the top », « mets le widget du total
# en premier », « make the histogram widget taller », « échange les deux widgets ». A widget made there (« mets un
# widget ... en premier », « mets trois widgets, le total en premier ») is not one changed; nor is a folder, nor a
# moving average, nor a widget on what is taller than something (« un widget des bâtiments plus hauts que 10 m »).
_WIDGET_SHOWN = (r"\b(?:repli|depli|masqu|cach|deplac|remont|mont(?!r|ag)|descend|agrandi|redimension|reorganis|reordonn"
                 r"|echang|invers|permut|fold(?!er)|unfold|collaps|mov(?!ing average)|reorder|rearrang|enlarg|resiz|hid"
                 r"|swap)\w*" + _BEFORE_WIDGET
                 + r"|\b(?:met\w*|plac\w*|put|place)(?: (?!(?:et|and|puis|then|un|une|a|an|new|nouve\w*|des|deux|trois"
                 r"|quatre|cinq|plusieurs|two|three|four|five|several|some|\d+)\b)[\w.']+){1,6}?"
                 r" widgets?\b[^.;]{0,60}?\b(?:en premier|en dernier|(?:tout )?en (?:haut|bas)|au debut|a la fin|first"
                 r"|last|on top|(?:to|at) the (?:top|bottom|end))\b"
                 r"|\bwidgets?\b[^.;,]{0,40}?\b(?:taller|shorter|bigger|smaller|larger|plus (?:haut|grand|petit|bas)\w*)\b"
                 r"(?! (?:que|qu'|than)\b)"
                 r"|\b(?:enlev|retir|ot|supprim|remov)\w* (?:le |the )?(?:titre|nom|title|name)\b[^.;,]{0,20}?\bwidgets?\b")
_WIDGET_CHANGE = _WIDGET_REMADE + "|" + _WIDGET_SHOWN
# What keeps a panel on a raster or a point cloud from being read as a widget to make there (``panel_coverage``): a
# widget remade, as before; one shown another way or moved, when the request makes none (first review of 26/12/2026:
# « ajoute un curseur sur le MNT et masque le nom du widget » makes one; second: « déplace le widget du MNT tout en
# haut du panneau » makes none, and set_widget with the skill modules is what it needs).
_WIDGET_MADE = r"\b(?:ajout\w*|cree\w*|creat\w*|add\w*|nouve\w*|new|fai[st]\w*|make|build|construi\w*)\b"
_COVERAGE_CHANGED = _WIDGET_REMADE + r"|^(?![\s\S]*" + _WIDGET_MADE + r")[\s\S]*?(?:" + _WIDGET_SHOWN + ")"
# What a request that only asks to look, compare or advise says: a skill is not joined to it (what a skill brings is
# for doing the task), except the skills that advise.
# A question, not an order: only tools that read are offered for it ("Quelle couleur ont les routes ?").
_QUESTION = re.compile(r"^\W*(?:quel(?:le)?s?|combien(?! d'habitants)|pourquoi|comment|est-ce|what|which|how many(?! (?:people|inhabitants))|how much|why|is there|are there)\b")
# 26/12/2026: the review of a panel asked as a question reads, and is offered nothing that changes (« Qu'est-ce qui
# cloche dans mon panneau ? », « Que penses-tu de ce panneau ? »). Only where the review speaks and the question is
# the whole request: « Qu'est-ce qui est à moins de 500 m des écoles ? Sélectionne-les » is an order, and these
# starts are not those of ``_QUESTION``, which wants_filtered_zip reads too.
_REVIEW_QUESTION = re.compile(r"^\W*(?:qu'est-ce qu[ie']|qu'en pense[sz]|que pense[sz]|que changer(?:ais|iez)|"
                              r"qu'ameliorer(?:ais|iez)|(?:tu|vous) (?:en )?pense[sz] quoi|(?:ton|votre|un) avis|"
                              r"any (?:thoughts|feedback))")
_ASKING = (r"\?\s*$|"
           r"\b(?:ne (?:change|modifie|touche|fais|fait|lance|charge|cree|remplace|supprime|calcule)\w* (?:rien|pas)|sans (?:rien )?(?:modifier|changer|"
           r"toucher|creer|charger|ajouter|telecharger|calculer|executer|lancer)|n'(?:ajoute|active|installe|execute|applique)\w* (?:rien|aucune?|pas)|"
           r"attends|wait\b|avant de l'appliquer|before (?:you )?appl\w+|don't (?:change|modify|add|apply|touch)|do not (?:change|modify|add|apply|touch)|"
           r"without (?:changing|modifying|adding|touching|creating|loading|downloading)|"
           r"propose\w*|suggest\w*|conseill\w*|advise|recommend\w*|dis-moi ce que|tell me what|compare\w*|que me conseilles|what would you)\b")
# (26/12/2026: panel-widgets says which widgets read a raster or a point cloud, « quels widgets pour ce MNT ? »)
ADVISING = frozenset({"projections", "brainstorm", "deliver", "datasets", "processing-diagnostics", "network-analysis", "bathymetry",
                      "imagery-analysis", "workflows", "panel-studio", "panel-review", "panel-widgets", "panel-design",
                      "basemaps", "configuration", "designer", "find-skills", "qgis-interface"})
# A request that studies: it counts, measures, looks for, checks. What the rules of a trade ask for beside its words.
_STUDY = (r"\b(?:calcul\w*|compt\w*|combien|analys\w*|etudi\w*|etudes?|crois\w*|reper\w*|cherch\w*|trouv\w*|identifi\w*|"
          r"recens\w*|inventori\w*|evalu\w*|estim\w*|mesur\w*|quantifi\w*|bilan|diagnosti\w*|verifi\w*|control\w*|"
          r"detect\w*|quel(?:le)?s?|comput\w*|count\w*|how (?:many|much)|analy[sz]\w*|stud(?:y|ies)|assess\w*|screen\w*|"
          r"find|identify|list|work out|measur\w*|estimat\w*|evaluat\w*|check\w*|detect\w*|audit\w*|which|what|where)\b")
# The rules of the trades and of the methods of data: their skill is joined only when no other rule speaks
ALONE = frozenset({"urban", "land", "protected", "hazards", "renewables", "quality", "spatial_stats", "indicators"})
# 27/12/2026: three trades more, which also give way to those above (« les équipements publics en zone inondable » is a
# study of hazards, « le nombre d'équipements pour 1 000 habitants » an indicator)
LATER = frozenset({"local_government", "mobility", "farming"})
ALONE |= LATER
# The rules of the skills joined only when no other rule joins one; ``design_whole`` comes before the others instead
SPARE = frozenset({"qgis_window", "basemap_advice", "configure", "skill_search", "run_python"})
_WHOLE = "design_whole"
_PROCESSING_REVIEW = re.compile(r"\b(?:prepar\w*|propos\w*|revoi\w*|revoir|review\w*|sans (?:lancer|executer)|"
                                r"without (?:running|executing)|before (?:running|executing))\b")

# 26/12/2026: « Ask the agent about … » of the menu of a widget or of a panel writes its name and its id in the request
# (« Widget “Usages” (m1.w3): », « Panel “Sites” (m1): »: core/modules/agent_ask.py, ModulesController.ask_agent). A
# widget is its id, in any language. A panel is its id in brackets after its title in quotation marks, after the word
# the menu writes for a panel in one of the languages of the dock: « "surface" (m2) » is a unit, whatever word comes
# before it (first review of 26/12/2026). The words below are those of i18n/FilterMate_*.ts, which a test reads.
_PANEL_WORDS = ("ፓነል", "اللوحة", "панел", "plafó", "panel", "bedienfeld", "πάνελ", "paneeli", "panneau", "पैनल", "pannello",
                "パネル", "패널", "paneel", "painel", "panou", "панель", "plošča", "แผง", "bảng", "面板")
_WIDGET_WORDS = ("መቆጣጠሪያ", "العنصر", "уиджет", "giny", "widget", "στοιχείο", "विजेट", "vezérlő", "ウィジェット", "위젯", "widżet",
                 "виджет", "gradnik", "วิดเจ็ต", "bileşen", "віджет", "vidjet", "tiện ích", "控件")


def _any_of(names: Sequence[str]) -> str:
    """One of ``names`` as ``plain`` reads them, the longest first."""
    return "(?:" + "|".join(sorted({re.escape(plain(name)) for name in names}, key=len, reverse=True)) + ")"


_TITLED = r"[\"“”„«»‹›「『] ?[^\n]{1,80}?[\"“”„«»‹›」』]"  # a title in the marks of any of these languages
_WIDGET_ID = r"\bm[1-9]\d{0,3}\.w[1-9]\d{0,3}\b"
_PANEL_NAMED = r"(?<![a-z])" + _any_of(_PANEL_WORDS) + r"\s?" + _TITLED + r" ?\(m[1-9]\d{0,3}\)"
# What the menu wrote at the start of a request, as it was written (not as ``plain`` reads it): it is no word of the
# user. The rules of the words read what follows, where « Widget » asks for no widget to make and the title is no
# place; so does what says a question (« Panneau « Sites » (m1) : pourquoi ces chiffres ? »).
_NAMED_FIRST = re.compile(
    r"^\W*(?:" + "|".join(re.escape(name) for name in sorted(_PANEL_WORDS + _WIDGET_WORDS, key=len, reverse=True))
    + r")\s?[\"“”„«»‹›「『]\s?[^\n]{1,80}?[\"“”„«»‹›」』]\s?[(（]m[1-9]\d{0,3}(?:\.w[1-9]\d{0,3})?[)）]\s*[:：]?\s*",
    re.IGNORECASE)
# Their rules: what they bring comes after what the words of the request ask for, tool by tool as the request has
# room, and their skill only when no other rule joins one (a panel named, then « découpe-le en deux panneaux », is
# split with the skill that splits)
NAMED = frozenset({"widget_named", "panel_named"})

# 26/12/2026: the order « Build » sends from the card of a plan (« Build these panels of the plan: “Sites”, “Bâti”. »:
# ui/controllers/agent_panels.py, _build), as each i18n/FilterMate_*.ts translates it, which a test reads. It is read
# whatever the language and the number of its words. The titles after it are the names of the panels, no words of the
# request (« “Tampon 100 m” » asks for no buffer): all that stands from the first quotation mark to the last is left out,
# with the place said after a title the plan holds twice (« “Sites” (au-dessus de FILTERING) »).
_PLAN_ORDERS = (
    "Build these panels of the plan", "Construis ces panneaux du plan", "እነዚህን የዕቅዱ ፓነሎች ገንባ", "ابنِ هذه اللوحات من الخطة",
    "Изгради тези панели от плана", "Construeix aquests plafons del pla", "Sestav tyto panely z plánu",
    "Byg disse paneler fra planen", "Baue diese Bedienfelder des Plans", "Κατασκεύασε αυτά τα πάνελ του σχεδίου",
    "Construye estos paneles del plan", "Rakenna nämä suunnitelman paneelit", "योजना के ये पैनल बनाएँ",
    "Építsd fel a terv ezen paneljeit", "Bangun panel-panel ini dari rencana", "Costruisci questi pannelli del piano",
    "計画のこれらのパネルを構築してください", "계획의 다음 패널을 구축하세요", "Bina panel-panel ini daripada pelan",
    "Bygg disse panelene fra planen", "Bouw deze panelen van het plan", "Zbuduj te panele z planu", "Construa estes painéis do plano",
    "Construiește aceste panouri din plan", "Построй эти панели из плана", "Zgradi te plošče iz načrta",
    "Bygg dessa paneler från planen", "สร้างแผงเหล่านี้ตามแผน", "Buuin ang mga panel na ito ng plano",
    "Plandaki şu panelleri kur", "Побудуй ці панелі з плану", "Rejadagi ushbu panellarni qur",
    "Hãy dựng các bảng này của kế hoạch", "构建计划中的这些面板")
_PLAN_ORDER = r"^\W*" + _any_of(_PLAN_ORDERS) + r"\s*[:፦]"
_PLAN_ORDER_RE = re.compile(_PLAN_ORDER)
_PLAN_TITLES = re.compile(r"“.*”(?: \((?:[^()]|\([^()]*\))*\))?", re.DOTALL)

# 27/12/2026: a request of the welcome (core/agent/example_prompts.py) is known before it is read. It brings the tools and
# the skill of its line of the catalog, whatever its language, by the key ``example:<its key>`` given to ``decide`` in
# ``rules``: the words of the table are French and English, and even in English they missed the tools of half of them.
EXAMPLE = "example:"
_BY_EXAMPLE: Dict[str, Rule] = {
    EXAMPLE + example.key: Rule(EXAMPLE + example.key, tools=example.tools, skill=example.skill,
                                needs="source" if example.group == _BRINGS_DATA else "")
    for example in _EXAMPLES}

# Tools by words. A rule that speaks offers its tools; the order of the words in the request is the order of the tools.
RULES: Tuple[Rule, ...] = (
    # --- reading the project
    _r("layers", r"\b(?:quelles?|liste\w*|which|what|list)\b.{0,25}\b(?:couches?|layers?)\b", "list_layers"),
    _r("filters_now", r"\b(?:quels? filtres?|filtres? (?:actifs?|en cours|appliques?)|(?:which|what) filters|"
       r"(?:active|current) filters)\b", "filter_state"),
    _r("favorites_list", r"\b(?:favori|favorite)", "list_favorites", also=r"\b(?:quel|quels|quelle|liste|mes|my|which|list|show|montre)\b"),
    _r("favorites_apply", r"\b(?:favori|favorite)", "apply_favorite", also=r"\b(?:applique|apply|utilise|use|reprends|recharge|load|mets|active)\w*\b"),
    _r("favorites_save", r"\b(?:favori|favorite)", "save_favorite", also=r"\b(?:garde|enregistr\w*|sauvegard\w*|memoris\w*|save|keep|store|ajoute|add)\b"),
    _r("sample", r"\b(?:echantillon|sample (?:of )?(?:features|rows|records)|quelques (?:entites|batiments|lignes|exemples)|"
       r"(?:montre|affiche|donne|show|give)\w*(?: moi| me)? (?:\d+|deux|trois|quatre|cinq|two|three|four|five|a few|some)"
       r" \w+|quels champs)", "sample_features"),
    _r("identify", r"\b(?:identif\w*|au point|at (?:the )?point|pixel|x ?= ?-?\d)", "identify_at"),
    _r("map_context", r"\b(?:echelle|scale|que vois-je|what (?:do i|can i) see|etendue|extent|emprise (?:actuelle|de la carte|visible)|"
       r"niveau de zoom|zoom level)\b", "map_context", not_words=r"\b(?:filtre|filter|garde|keep|mets|met|set|passe|regle)\b"),
    _r("view_map", r"\b(?:regarde (?:la )?carte|look at the map|view the map|image de la carte|map image|"
       r"capture (?:d'ecran )?de la carte|screenshot of the map)", "view_map"),
    # --- filtering beyond the core
    _r("geometry", r"\b(?:emprise (?:actuelle|visible|de la carte)|(?:current|visible|map|screen) extent|wkt|"
       r"(?:dans|in|within|inside) (?:ce|cette|le|la|the|this) (?:polygone|polygon|rectangle|zone dessinee|drawn area))",
       "geometry_filter"),
    _r("point_cloud", r"\b(?:lidar|nuage de points|point cloud|points? (?:sol|ground|de la classe)|classe (?:sol|bati\w*|vegetation)|"
       r"ground points|intensite|intensity)", "point_cloud_filter", needs="point_cloud"),
    _r("select", r"\b(?:selectionn(?:e|er|ez)|select|surligne|highlight)\b", "select_features"),
    # --- the map and the layer tree
    _r("tree", r"\b(?:group(?:e|er|ez|es|s|ed|ing|ements?)?|range\w*|"
       # 27/12/2026: the layers put in order, said without « range » nor « groupe » (« trie mes couches », « tidy up the layers »)
       r"(?:organi[sz]\w*|reorgani[sz]\w*|class(?:e|er|ez)|tri(?:e|er|ez)|mets? de l'ordre dans|tidy(?: up)?|sort(?: out)?|arrange) "
       r"(?:toutes |all )?(?:(?:les|mes|ces|the|my|these|of the|of my) )?(?:couches|layers)|"
       r"ordre des couches|layer order|reorder|reordonn\w*|au[- ]dessus|au[- ]dessous|"
       r"en dessous|(?:sous|under|dessous|devant|derriere|behind|in front of) (?:celle|ceux|la couche|les couches|the layer|those|that)|"
       r"first position|premiere position|(?:above|below|on top of|underneath) the|arbre des couches|layer tree|"
       r"deplace\w* .{0,30}couche|move .{0,30}layer)\b", "group_layers",
       not_words=r"\b(?:au[- ]dessus|au[- ]dessous|en dessous|above|below|over|under) (?:de |d'|of )?\d|\bne change rien\b"),
    _r("rename", r"\b(?:renomm\w*|rename)\b", "rename_layer"),
    _r("bookmark", r"\b(?:signets?|bookmarks?)\b", "bookmark"),
    _r("theme", r"\b(?:themes? (?:de (?:la )?carte|d'affichage)|map themes?|(?:garde|enregistre|sauvegarde|save|keep) (?:la |cette |this |the )?(?:vue|view)\b)",
       "map_theme"),
    _r("crs_set", r"\b(?:lambert|epsg|reprojet\w*|projection|scr\b|crs\b|utm\b|web mercator|rgf ?93|wgs ?84|mercator|systeme de coordonnees|coordinate system)",
       "set_project_crs", not_words=r"\b(?:au point|at (?:the )?point|x ?= ?-?\d)"),
    _r("crs_advice", r"\b(?:quel(?:le)? (?:projection|scr|crs)|(?:which|what|best) (?:projection|crs)|projection (?:adaptee|adequate|suited)|"
       r"conseill\w* .{0,25}(?:projection|scr|crs)|advise .{0,25}(?:projection|crs)|(?:projection|crs) (?:for|pour))", "suggest_crs set_project_crs",
       skill="projections", needs="layer"),
    _r("place", raw=r"(?i:\b(?:zoom\w*|va|aller|go|fly|pan)\s+(?:sur|a|à|on|to|in)\s+)(?!(?i:la |le |les |l'|the |this |ce |cette |mes |my ))[A-ZÉÈÀ]",
       tools="find_place"),
    _r("address", r"\b(?:adresse|address|geocod\w*|ou (?:se trouve|est)|where is)\b", "find_place"),
    # --- styles and labels
    _r("style", r"\b(?:colo[ru]\w*|colour\w*|couleur\w*|colorie\w*|symbolog\w*|"
       r"(?<!avec leurs )(?<!avec ses )(?<!avec leur )(?<!avec son )(?<!with their )(?<!with its )style\w*|"
       r"gradu\w*|categoris\w*|degrade\w*|choropleth\w*|"
       r"opacit\w*|transparen\w*|heat ?map|carte de chaleur|proportionn?\w*|semis de points|dot ?(?:density|map)|2\.5 ?d|repartition|"
       r"un point pour|one dot|carte (?:thematique|de la population|de population|de densite)|thematic map|"
       r"(?:en|in) \d+ classes?|classes? (?:de|d')|epais\w*|thick\w*|thinner|plus fin\w*|dark (?:blue|red|green|grey|gray)|\b3d\b|"
       r"\b(?:bleu|rouge|vert|jaune|violet|rose|blue|red|green|yellow|purple|pink)\b|mets? en (?:rouge|vert|bleu|gris|jaune|orange|noir|blanc)|"
       r"(?:red|green|blue|grey|gray|yellow|orange|black|white) (?:and|et|for|pour))", "set_layer_style",
       skill="cartography", needs="layer", not_words=r"\b(?:joli|beau|belle|moderne|modern|palette|daltoni\w*|colou?r ?blind|"
       r"lisible|casing|svg|elegan\w*|harmoni\w*|bien differentes|palettes?)\b|\b(?:filtre|filter)\w* .{0,30}\bcolor|^[^.]*\bexport\w* "
       r"le graphique"),
    _r("style_map_by", r"\b(?:carte|map)\b .{0,40}\b(?:selon|par|by|according to)\b", "set_layer_style", skill="cartography", needs="layer",
       not_words=r"\b(?:filtre|filter|joli|beau|moderne|palette|daltoni\w*|lisible|casing|svg|chart|graphique|propose\w*|suggest\w*|conseill\w*)\b"),
    _r("style_design", r"\b(?:joli|jolie|beau|belle|moderne|modern|palette\w*|daltoni\w*|colou?r ?blind|lisible\w*|readable|casing|svg|"
       r"elegan\w*|harmoni\w*|bien differentes|clearly different|style de carte routiere|road ?map style)\b",
       "design_style list_palettes", skill="styles", needs="layer",
       also=r"\b(?:style|couleur|color|colour|colore|palette|symbol)"),
    _r("labels", r"\b(?:etiquet\w*|label\w*|annot\w*|(?:nom|noms|name|names) (?:des|du|de la|of the) .{0,40}(?:sur|on) (?:la|the) carte|"
       r"show the names|affiche\w* les noms|write the name|ecris le nom|toponym\w*|noms? .{0,40}(?:se lisent mal|illisibles?|hard to read)|avec (?:leurs|leur|les) noms|with (?:their |the )?names|"
       r"fond blanc|white (?:box|background|halo)|halo)", "set_labels"),
    _r("presets", r"\b(?:style officiel|official style|comme l'ign|like the ign|(?:ign|osm) style|bd ?topo.{0,20}style|style.{0,20}bd ?topo|"
       r"preset)", "list_style_presets apply_style_preset"),
    _r("cartogram", r"\b(?:anamorphos\w*|cartogram\w*|dorling|cercles? qui ne se chevauchent|non-?overlapping circles|hexagon\w*|grille hexagonale|"
       r"tile map)", "make_cartogram", skill="cartograms", needs="vector"),
    _r("contours", r"\b(?:courbes? de niveau|contour lines?|isolignes?|isohypses?|contours? (?:every|tous les))", "contour_lines",
       skill="terrain", needs="raster"),
    _r("relief", r"\b(?:ombrage|hillshade|shaded relief|relief (?:map|ombre)|carte (?:du terrain|de relief)|terrain map)",
       "set_layer_style duplicate_layer", also=r"\b(?:mnt|dem|terrain|relief|altitude|elevation|hillshade|ombrage)\b",
       skill="terrain", needs="raster", not_words=r"\b(?:nouvelle couche|new layer|calcule|compute|calculate)\b"),
    # --- print layouts
    _r("layout_make", _LAYOUT, "create_layout", skill="layouts", needs="layer", also=r"\b(?:fai\w*|fais|prepar\w*|cree\w*|genere\w*|"
       r"make|create|build|generate|prepare)\b|\b(?:une|a|an) (?:mise en page|layout|atlas)"),
    _r("print_ready", r"\b(?:pret\w* a imprimer|ready to print|print-ready|prete? pour l'impression|en a[0-4]\b|pdf a[0-4]|a[0-4] pdf|"
       r"pdf (?:de|of) (?:ma|la|my|the) carte|carte (?:en|au format) pdf)", "create_layout", skill="layouts", needs="layer"),
    _r("layout_export", r"\b(?:export\w*|imprim\w*|print\w*|pdf|png|jpe?g|svg|dpi)", "export_layout", also=_LAYOUT),
    _r("layout_edit", r"\b(?:ajout\w*|mets|met|place\w*|deplace\w*|retir\w*|supprim\w*|change\w*|modifi\w*|add|put|move|remove|edit|resize|update)\b",
       "edit_layout", also=_LAYOUT, not_words=r"\b(?:fai\w*|cree\w*|genere\w*|make|create|build|generate|prepar\w*)\b"),
    _r("layout_read", r"\b(?:que contient|what(?:'s| is) in|contenu de la mise en page|describe the layout|lis la mise en page|read the layout)",
       "describe_layout", also=_LAYOUT),
    _r("layout_open", r"\b(?:ouvr\w*|open)\b", "open_layout", also=_LAYOUT),
    _r("atlas", r"\b(?:atlas|une page par|one page per)", "create_layout set_atlas", skill="layouts", needs="vector"),
    _r("atlas_preview", r"\b(?:page suivante|next page|apercu de l'atlas|preview the atlas)", "preview_atlas", also=r"\batlas"),
    # --- charts and widgets
    # 26/12/2026: panels worked out with the user (a brief, a plan, the build, a review) have a skill of their own. Read
    # from the start of the request, so that it comes before the rules of the panels below: only when the request says
    # the work is done together, or asks what is there to be made better, not for a precise order (« Crée un panneau
    # Zones avec une liste »).
    # 26/12/2026: « Ask the agent about … » of the menu of a widget or of a panel writes its name and its id in the
    # request (``NAMED``, above): what is named this way is there already, and is changed in its place.
    _r("widget_named", _WIDGET_ID, "set_widget remove_widget", skill="modules", needs="layer"),
    _r("panel_named", _PANEL_NAMED, "set_module create_widget set_widget remove_module", skill="modules", needs="layer"),
    # 26/12/2026: a panel there is, read and judged (above ``_REVIEWED``). It speaks where its words that judge
    # stand (``_review_place``): « Crée un panneau Zones, puis relis-le » makes first. A panel of QGIS or of the world
    # (a sign, a board on a road) is no custom panel: ``_reviewed`` reads it of the panel that is judged.
    _r("panel_review", _REVIEWED, "describe_module", skill="panel-review"),
    # Follow-up of 26/12/2026: whether it speaks, and where, is read by ``_worked_out`` and ``_studio_placed``
    _r("panel_studio", _PANELS_OR_WIDGETS, "show_plan", skill="panel-studio", needs="vector"),
    _r("plan_ordered", _PLAN_ORDER, "create_module create_widget", skill="modules", needs="vector"),
    # 2026-12-14: a panel of many widgets made several panels that work together (split_module), and how to lay them out
    # (follow-up of 26/12/2026: what is cut is the panel, in the same clause: « sépare la couche et construisons un
    # panneau » cuts a layer)
    _r("panel_split", r"\b(?:decoup\w*|scind\w*|separ\w*|divis\w*|coupe\w*|split\w*|break\w* up)\b(?: (?:et|and) \w+)?"
       r"(?:(?!\b(?:et|and|puis|then)\b)[^,;.!?\n]){0,30}" + _PANEL
       + r"|\b(?:en|dans|into|in) (?:plusieurs|deux|trois|several|two|three|multiple) (?:panneaux|panels)\b"
       r"|\b(?:(?:fai\w*|cree\w*|construi\w*|make|create|build) )?(?:plusieurs|several|multiple) (?:panneaux|panels) (?:qui (?:fonctionnent|travaillent|marchent) ensemble|"
       r"that work together)|\b(?:fai\w*|make)\b.{0,12}\b(?:plusieurs|several|multiple) (?:panneaux|panels) "
       r"(?:de|from|of|with) (?:celui-ci|ce panneau|this one|this panel|it)\b|\btrop de widgets\b|\btoo many widgets\b|"
       + _PANEL + r".{0,30}\b(?:trop (?:long|charge|plein|grand)|too (?:long|crowded|full|busy|big))\b",
       "split_module", skill="panel-design", needs="vector"),
    # 24/12/2026: what reads a raster, a point cloud or a photo in a panel, and the table of one field, have a skill of
    # their own. Read from the start of the request, so that it comes before the rule of panels below: only when the
    # widget is said to be of one (« un curseur sur le MNT »), or of what was said before (« J'ai un MNT. Ajoute un
    # curseur pour ses altitudes »), not when the request names one elsewhere (« a panel of my buildings, the DEM
    # stays under it »).
    _r("panel_coverage", r"^[\s\S]*?(?:" + _WIDGET_OR_PANEL + r"[^,;.!?\n]{0,60}?" + _COVERAGE + r"(?!(?: \S+){0,2} (?:en "
       r"(?:arriere[ -])?fond|dessous|under|behind|below|in the background|as (?:a )?background))"
       r"|" + _COVERAGE + r"[\s\S]{0,120}?" + _WIDGET_OR_PANEL + r"[^,;.!?\n]{0,60}?\b(?:ses|son|sa|leurs?|its|their|"
       r"altitudes?|pixels?)\b)", "create_widget", skill="panel-widgets", needs="layer", not_words=_COVERAGE_CHANGED),
    # 27/12/2026: the panels that are there, laid out (above ``_ARRANGED``, read by ``_layout_place``)
    _r("panel_layout", _ARRANGED, "set_module set_widget", skill="panel-design", needs="vector"),
    # Follow-up of 27/12/2026: what these words left out, each with the one tool it needs (``_PAGE_SET``)
    _r("panel_page", _PAGE_SET, "set_module", skill="panel-design", needs="vector", not_words=_ON_PAPER),
    _r("pages_kept", _PAGES_KEPT, "describe_module set_module", skill="panel-design", needs="vector", not_words=_ON_PAPER),
    _r("tile_sized", _TILE_SIZED, "set_widget set_module", skill="panel-design", needs="vector",
       not_words=_ON_PAPER + r"|\bwidgets?\b"),  # said a widget: ``widget_change``
    _r("panel_margin", _MARGIN, "set_module", skill="panel-design", needs="vector", not_words=_ON_PAPER),
    _r("panel_icon", _ICON, "set_widget set_module", skill="panel-design", needs="vector"),
    _r("custom_tabs", r"\b(?:onglet\w*|custom tabs?|panneaux? personnalis\w*|custom panels?|module\w*)", "create_module set_module remove_module create_widget",
       skill="modules", needs="vector"),
    # 2026-12-08: "panneau" alone offered nothing; since 2026-12-13 every widget is a row of a custom panel
    # 26/12/2026: « conçois », « design » too: with what the panel holds, an order (``_PANEL_CONTENT`` keeps it from the
    # conversation above)
    # Follow-up of 26/12/2026: several of them too (« construis les panneaux du plan », « create two panels »), as the
    # object of the verb (« fais une carte des panneaux » draws signs) and not cut out of one that is there
    _r("panel_make", r"\b(?:cree\w*|creer|fai\w*|construi\w*|fabriqu\w*|prepar\w*|genere\w*|concois|concev\w*|make|create|build|"
       r"design|set up)\b.{0,30}\b" + _PANEL + r"|(?<!\ben )\b(?:cree[rz]?|creons|fai(?:s|re|tes|sons)|construi(?:s|re|sez|sons)|"
       r"fabriqu(?:e|er|ez|ons)|make|create|build|set up)" + _TO_IT + _NAMED_SO + r"(?:" + _PANEL + r"|" + _SEVERAL_PANELS + r")" + _NOT_RESHAPED
       + r"(?! en (?:decoup|scind|separ|divis))",
       "create_module create_widget", skill="modules", needs="vector"),
    _r("panel_widget", _IN_PANEL, "create_widget remove_widget", skill="modules", needs="vector"),
    # 2026-12-13: the panels a project could use, proposed on a card from its profile (propose_panels)
    _r("panels_proposed", r"\b(?:(?<!\ba )propos\w*|sugger\w*|suggest\w*|recommand\w*|recommend\w*|offer\w*|quels?|which|what)\b"
       r".{0,40}\b(?:panneaux?|panels?|duos?)\b|\bset up (?:my|this|the) project\b|\bprepar\w* (?:mon|ce|le) projet\b",
       "propose_panels", skill="modules", needs="vector"),
    # 2026-12-18: « fais-moi un dashboard » built one long panel unasked; the card asks which dashboard first. Not for
    # a dashboard that is there (deleted, exported, added to, not working): its words alone would offer the card.
    _r("dashboard_asked", r"\b(?:dashboards?|tableaux?[ -]de[ -]bords?)\b|\b(?:cree\w*|creer|fai\w*|construi\w*|fabriqu\w*"
       r"|prepar\w*|genere\w*|make|create|build|set up|met\w* en place|veux|voudrais|want|need|besoin)\b.{0,40}\bduos?\b",
       "propose_panels", skill="modules", needs="vector",
       not_words=r"\b(?:supprim\w*|retir\w*|enlev\w*|efface\w*|delete\w*|remove\w*|export\w*|pourquoi|why"
                 r"|casse\w*|broken|vide|empty|ne (?:se |s')?\w+ (?:pas|plus)|(?:does|is|do)(?: not|n't))\b"
                 r"|\b(?:au|aux|dans (?:le|mon|ce)|sur (?:le|mon|ce)|to|in|into|on) (?:the |my |this )?"
                 r"(?:dashboards?|tableaux?[ -]de[ -]bords?)\b"),
    _r("chart", r"\b(?:graphique|chart|histogramm\w*|histogram|camembert|pie chart|treemap|diagramme|boxplot|boite a moustaches|"
       r"grands chiffres|big numbers|kpi\b|sunburst|sankey|radar chart|scatter ?plot|(?:line|area|bar) (?:chart|plot)|"
       r"en barres?|distribution des|trace une (?:aire|courbe|barre)|plot (?:the|a))", "show_chart"),
    _r("chart_in_layout", r"\b(?:graphique|chart|diagramme|infographi\w*)\b .{0,40}\b(?:dans|in|into|sur|on)\b .{0,12}(?:mise en page|layout|atlas)",
       "add_chart_to_layout"),
    _r("chart_export", r"\b(?:export\w*|enregistr\w*|sauvegard\w*|save|png|jpe?g|svg|pdf)", "export_chart",
       also=r"\b(?:graphique|chart|histogram\w*|camembert|diagramme)"),
    _r("infographic", r"\b(?:infograph\w*)", "show_chart show_infographic export_infographic", skill="charts", needs="vector"),
    _r("widget", r"\b(?:widgets?|curseurs?|sliders?|tableau de bord|dashboard|bouton par|button for each|fenetre qt|"
       r"qu'elle suive mes filtres|follow my filters)", "create_widget", skill="modules", needs="vector",
       not_words=_IN_PANEL),
    _r("widget_remove", r"\b(?:retire|supprime|remove|delete)\w* (?:le |the )?widget", "remove_widget"),
    # 23/12/2026: a widget changed in its place (set_widget), as its form changes it
    # (a rule of its own, not in panel_widget: a tool of its weight there pushed out the style of a request to create;
    # a chart or a list changed in a panel without the word « widget » finds it in the index, through use_tools)
    _r("widget_change", _WIDGET_CHANGE, "set_widget", skill="modules", needs="vector"),
    # --- bringing data in
    _r("add_file", r"(?:https?://|\.(?:gpkg|shp|geojson|tiff?|csv|kml|gml|zip|parquet|fgb)\b|\b(?:mon|ma|my) (?:fichier|file)\b|"
       r"\b(?:fichier|file) (?:local|de mon)\b|/home/|[a-z]:\\)", "add_layer", not_words=r"\b(?:wfs|getcapabilities)\b"),
    _r("catalogue_lookup", _CATALOGUE, "search_datasets", skill="datasets", needs="source",
       also=r"\b(?:cherch\w*|trouv\w*|search|find|look for)\b", not_words=_SOURCE_SETTINGS),
    _r("open_data", _CATALOGUE, "search_datasets", skill="open-data", needs="source", also=_BRING,
       not_words=_SOURCE_SETTINGS),
    _r("resource_check", r"\b(?:wfs|wms|wmts)\b", "search_open_data",
       skill="datasets", needs="source", also=r"\b(?:verifi\w*|control\w*|test\w*|check|verify)\b"),
    _r("file_check", r"\b(?:geojson|geopackage|gpkg|fichier (?:du portail|de data\.gouv)|catalogue file)\b", "check_dataset_file",
       skill="datasets", needs="source", also=r"\b(?:verifi\w*|control\w*|test\w*|check|verify)\b"),
    _r("service", r"\b(?:wfs|wms|wmts|geoplateforme|geoportail|georisques|zones? inondables?|flood (?:zones?|areas?)|bd ?topo|bd ?ortho|"
       r"cadastre|parcellaire|corine|inspire|de l'ign|from the ign|ign (?:data|layers?))", "add_service_layer", skill="open-data",
       needs="source", also=_ADD, not_words=r"\b(?:style|formulaire|form)\b|https?://"),
    # The parcels and the cadastre by their other words ("les parcelles cadastrales de Blagnac"), for a request that brings
    # data in: not a verb that looks (affiche, show), not a request about a layer the project holds (a field, a buffer).
    _r("service_parcels", r"\b(?:cadastr\w*|parcel(?:le)?s? (?:de |d'|du |des |of |in |for ))", "add_service_layer",
       skill="open-data", needs="source", also=_BRING,
       not_words=r"\b(?:style|formulaire|form|champs?|fields?|colonnes?|columns?|buffer|tampon|selection\w*|selected|slectionn\w*)\b|https?://"),
    _r("imagery", r"\b(?:sentinel|landsat|imagerie|imagery|image satellite|satellite (?:image|scene)|scenes? satellite)", "search_imagery add_layer",
       skill="open-data", needs="source"),
    _r("basemap", r"\b(?:fonds? de carte|fonds? (?:neutre|sombre|clair|satellite|osm|carto|esri|ign)|basemaps?|base maps?|background map|"
       r"tuiles|xyz|google (?:maps|satellite)|esri|carto positron|opentopomap|orthophoto)", "add_basemap",
       not_words=r"\bstyle\b|\b(?:mon|ma|my) orthophoto|\bsur l'orthophoto|\bon the orthophoto"),
    _r("elevation", r"\b(?:mnt|dem|modele numerique|elevation|copernicus)", "add_elevation", skill="terrain", needs="source",
       also=r"\b(?:telecharg\w*|ajout\w*|download|add|get|fetch|recuper\w*|couvrant|covering)", not_words=r"\b(?:depuis|a partir du|from the) (?:mnt|dem)\b"),
    _r("population", r"\b(?:habitants? vivent|combien d'habitants|how many (?:people|inhabitants)|people live|inhabitants (?:of|in|living)|"
       r"population (?:de chaque|of each)|worldpop|ghsl)", "add_population"),
    _r("population_place", raw=r"\b(?:vivent|live|living|habitants|inhabitants|people)\b.{0,15}\b(?i:a|à|in|de|of)\s+[A-ZÉÈÀ]", tools="find_place"),
    _r("osm", r"\b(?:openstreetmap|osm\b|overpass)", "add_osm_features", skill="openstreetmap", needs="source", also=_ADD,
       not_words=r"\bfonds? |\bbasemap|\btuiles|\bcoupe|\bdesactiv|\bconnecteur|\bconnector"),
    _r("data_of_place", raw=r"(?i:\b(?:ajout\w*|charg\w*|telecharg\w*|import\w*|recuper\w*|add|load|download|import|fetch|get|"
       r"affich\w*|show|voudrais|veux|want|would like|give me|donne(?:-moi)?|trouve\w*|find|need|besoin de)\s+)(?:\S+\s+){1,8}"
       r"(?i:(?:de|du|des|d'|of|in|for|autour de|around|near))\s*['\"]?[A-ZÉÈÀ]", tools="find_place add_osm_features",
       skill="openstreetmap", needs="source", not_words=r"https?://|\.gpkg|\bfichier|\bfile\b|\btable\b|\bsentinel|\bimage\b|\bmnt\b|\bdem\b|\bbase\b|\bgeoplateforme\b|\bwfs\b|"
       r"\b(?:couche|layer|champ|field|valeurs?|values?|statistiques?|statistics|colonne|column|attribut\w*)\b"),
    _r("local_copy", r"\b(?:copie locale|local copy|copie en local|copy (?:it |them )?locally|copie-les en local|ne depend plus|no longer depend)", "local_copy"),
    _r("remove", r"\b(?:retir\w*|supprim\w*|enleve\w*|efface\w*|ferme\w*|remove|delete|close|drop)\b (?:\S+ ){0,2}(?:couches?|layers?)\b(?! (?:de|d'))",
       "remove_layers", not_words=r"\bfiltr\w*|\bfilter\w*"),
    _r("database", r"\b(?:postgis|postgresql connection|base de donnees|database)\b|\btables? (?:de la |du |of the )?(?:base|database|schema)|"
       r"\b(?:base|database)\b .{0,30}\btables?\b|\btables? \w+ (?:de la base|du schema)|\btables? .{0,20}\b(?:base|database)\b", "list_database_tables add_database_table",
       not_words=r"\b(?:filtre\w*|lent|lente|slow)\b"),
    # --- analysis and editing
    _r("bathymetry", r"\b(?:bathymetr\w*|barimetr\w*|fonds? marins?|seafloor|seabed relief)\b",
       "bathymetry_sources search_open_data describe_layer", skill="bathymetry"),
    _r("network_analysis", r"\b(?:isochron\w*|aires? de desserte|service areas?|iso[ -]?areas?|"
       r"reachable (?:lines|roads|segments)|troncons accessibles)\b",
       "propose_service_area processing_catalogue describe_layer", skill="network-analysis"),
    _r("imagery_analysis", r"\b(?:ndvi|indice de vegetation normalise|normalized difference vegetation index)\b",
       "describe_layer describe_algorithm propose_processing", skill="imagery-analysis"),
    _r("processing_history", _PROCESSING_HISTORY_WORDS, "processing_history"),
    _r("processing_diagnostics", r"\b(?:diagnos\w*|disponib\w*|introuvab\w*|manqu\w*|bloqu\w*|"
       r"unsupported|unavailable|missing|installed|inspects?|dependanc\w*|dependenc\w*)\b",
       "diagnose_processing processing_catalogue find_algorithms describe_algorithm", skill="processing-diagnostics",
       also=r"\b(?:processing|algorithmes?|algorithms?|plugins?|extensions?|providers?|fournisseurs?)\b"),
    _r("processing_chain_review", r"\b(?:chaine de traitements?|chaine processing|processing (?:chain|workflow))\b",
       "propose_processing_chain describe_algorithm", skill="workflows", needs="layer", also=_PROCESSING_REVIEW.pattern),
    _r("processing_map_review", r"\b(?:intersections?|intersecte[rz]?|intersect)\b",
       PROPOSE_PROCESSING_MAP, skill="workflows", needs="layer", also=_LAYOUT),
    _r("processing", r"\b(?:zone tampon|tampon|buffer\w*|centroi\w*|dissolv\w*|dissolution|fusion de couches|union des|clip\w*|decoupe\w* (?:la |le |les )?couche|"
       r"nouvelle couche|new layer|processing|algorithm\w*|algorithme|statistiques? zonales?|zonal|voronoi|convex hull|enveloppe convexe|"
       r"jointure spatiale|join by location|plus court chemin|shortest path|moyenne de chaque|mean of each|(?:calcule|compute|calculate)\w* .{0,25}(?:pente|slope))",
       "describe_algorithm run_algorithm", skill="analysis", needs="layer",
       not_words=r"\b(?:filtre\w*|filter|garde|keep|selectionn\w*|panneau|panel)\b"),
    _r("algorithms_find", r"\b(?:quel(?:s|le|les)? algorithmes?|which algorithms?|find (?:an )?algorithm|algorithme (?:propose|disponible)|"
       r"est propose par processing)", "find_algorithms"),
    _r("field_calc", r"\b(?:(?:ajoute|add|cree|create)\w* (?:aux? \w+ )?(?:un |a |le |the )?(?:nouveau |new )?champ|nouveau champ|new field|"
       r"champ calcule|calculated field|field calculator|calculatrice de champ|divisee? par|divided by)", "add_field", skill="analysis",
       needs="vector"),
    _r("join", r"\b(?:joins?|jointure|join\b|rattach\w*)\b", "join_layers"),
    _r("form", r"\b(?:formulaires?|forms?\b|liste deroulante|dropdown|obligatoire|required field|contrainte|constraint|libelle|valeur par defaut|"
       r"default value|relations?\b|dependent des|depend on|(?:relie|rattache|link)\w* .{0,30}(?:par|by) le code)", "set_form relations", skill="forms",
       needs="vector", not_words=r"\bformulaire a verifier|\bform to (?:check|review)"),
    _r("edit_values", r"\b(?:(?:mets|met|change|modifie|corrige|set|update|edit|fix)\w* .{0,40}(?:champ|field|valeur|value|attribut)|"
       r"(?:champ|field) \w+ (?:a|to)\s)", "update_features", skill="editing", needs="vector",
       not_words=r"\b(?:filtre|filter|style|couleur|color|etiquet|label|ajoute aux? \w+ un champ)\b"),
    _r("edit_delete", r"\b(?:supprim\w*|efface\w*|delete|erase|remove)\w* .{0,40}\b(?:donnees|data|entites?|features?|troncons?|lignes?|records?|rows?)\b|"
       r"\bdisparaiss\w*|\bdoivent disparaitre|\befface\w* \w+ (?:des|du|de la|from)\b", "delete_features", skill="editing", needs="vector",
       not_words=r"\b(?:supprim|retir|efface|remove|delete|clear|erase)\w* (?:\w+ ){0,2}(?:filtres?|filters?|selections?|favoris?|favorites?|styles?|labels?|etiquettes?)\b"),
    _r("edit_add", r"\b(?:ajoute|add)\w* (?:un |une |a |an )?(?:point|puits|entite|feature|ligne|polygone|well)\b .{0,30}\b(?:nomme|named|en|at|a la couche|to the)",
       "add_features", skill="editing", needs="vector"),
    _r("model", r"\b(?:modeles? (?:processing|graphique|reutilisable)|processing models?|graphical model\w*|model builder|editeur de modeles|"
       r"model editor|reusable model|modele (?:vide|reutilisable)|editeur graphique de modeles)", "show_code", skill="processing-models", needs="layer",
       not_words=r"\bfiltres?\b"),
    # A script to keep (the model rule of the chat: a script the user asks for goes through show_code, never as text).
    _r("script", r"\b(?:scripts? (?:pyqgis|python|processing|qgis|de traitement)|(?:pyqgis|python|processing) scripts?|"
       r"(?:ecri\w*|redige\w*|fai\w*|cree\w*|genere\w*|donne\w*|prepare\w*|write|make|create|generate|give|build|code)\b"
       r".{0,25}\bscripts?)\b", "show_code",
       not_words=r"\b(?:execute\w*|lance\w*|run|fai\w* tourner) (?:(?:ce|le|mon|this|the|my) )?scripts?\b"),
    _r("objects", r"\b(?:sam\b|segment\w*|ressemblent|look like|similar|similaire\w*|redessine\w*|toits? qui)", "segment_objects similar_objects",
       skill="raster-objects", needs="raster"),
    _r("detect", r"\b(?:detect\w*|reper\w*|trouv\w*|extrai\w*|cartographi\w*|compte\w*|find|extract|locate|count|map)\b.{0,60}"
       r"\b(?:batiments?|toits?|piscines?|serres?|vignes?|buildings?|roofs?|(?:swimming )?pools?|greenhouses?|vineyards?)\b.{0,60}"
       r"\b(?:ortho\w*|images? aeriennes?|photos? aeriennes?|aerial (?:image|photo)\w*)", "detect_objects",
       skill="raster-objects", needs="raster", not_words=r"\b(?:ressembl\w*|look like|similar|similaire\w*|selectionne\w*|selected)\b"),
    # --- FilterMate itself and QGIS
    _r("settings", r"\b(?:reglages?|parametres?|settings?|preferences?|theme sombre|dark theme|langue de l'interface|interface language|"
       r"cache des requetes|query cache|timeout|l'interface de filtermate|filtermate'?s? interface)\b|\bfiltermate\b.{0,40}\b(?:theme|langue|language|cache|timeout)|"
       r"\bs'arretent au bout|laisse-leur|times? out",
       "get_setting change_settings", not_words=r"\b(?:set ?up|configure|configurer|configuration)\b"),
    _r("settings_find", r"\b(?:quels? (?:reglages?|parametres?)|which settings|what settings|a quoi sert)", "describe_settings"),
    _r("slow", r"\b(?:lent|lente|lenteur|slow\w*|trop long|too long|se fige|freez\w*|performance)\b", "diagnose_performance"),
    _r("profile_export", r"\b(?:profils?|profiles?)\b|\bsous le nom\b", "export_settings_profile", also=r"\b(?:reglages?|settings?|parametres?)\b",
       not_words=r"\b(?:applique|apply|charge|load)\b"),
    _r("profile_apply", r"\b(?:profils?|profiles?)\b", "apply_settings_profile", also=r"\b(?:applique|apply|charge|load)\w*\b"),
    _r("sources_switch", r"\b(?:active|desactive|coupe|enable|disable|turn (?:on|off)|tick|untick|coche|decoche)\b", "agent_options turn_on_agent_options turn_off_agent_options",
       also=r"\b(?:sources?|connect\w+|plateformes?|platforms?|data\.gouv|osm|mcp|recherche web|web search|pour l'agent|for the agent)\b",
       not_words=r"\b(?:j'ai|i have|i've|deja|already|est active|is (?:enabled|on)|ne l'active pas|don't (?:enable|activate)|n'active rien)\b"),
    _r("sources_read", r"\b(?:quelles? sources?|which sources|what sources)\b", "agent_options"),
    _r("settings_link", r"\b(?:ouvre|open|lien vers|link to|montre|affiche|show|display|ou (?:l'active|activer)|where to (?:enable|activate))\b "
       r".{0,25}\b(?:reglages|parametres|settings|configuration|activer|enable)\b",
       "show_settings_link"),
    _r("panel_options", r"\b(?:exploring|pipette|eyedropper|tracking|linking|panneau (?:exploring|filtering|exporting)|(?:options?|reglages?) (?:de la couche|d'export|exploring|filtering)|"
       r"champ d'affichage|display (?:name|field)|au lieu de l'identifiant|instead of the id|bouton de suivi|(?:l')?exploration des|"
       r"options? (?:de )?filtermate|filtermate options?|options? .{0,25}(?:suivi|lien|tracking|linking))",
       "layer_options set_layer_options set_exploring",
       skill="panels", needs="layer"),
    _r("panel_export", r"\b(?:prepare l'export|prepare the export|options? d'export|export options?|format d'export|export format)\b", "export_options set_export_options",
       skill="panels", needs="layer"),
    _r("panel_pick", r"\b(?:choisir moi-meme|pick .{0,20}myself|dessin\w* une zone|draw(?:ing)? an area|arme la pipette|clique pour moi|click for me)", "set_exploring"),
    _r("panel_export_open", r"\b(?:format|dossier|folder|zip|geopackage|gpkg|csv|shapefile)\b", "export_options set_export_options", section="exporting"),
    _r("panel_filtering_open", r"\b(?:option|suivi|tracking|lien|link)\w*", "layer_options set_layer_options", section="filtering"),
    _r("skill_save", _SKILL_KEPT, "propose_skill"),
    _r("note_add", r"\b(?:retiens|souviens|remember|keep in mind|note (?:du projet|that)|project note)", "add_project_note"),
    _r("note_remove", r"\b(?:retire|supprime|remove|delete|oublie|forget)\w* (?:la |the )?note", "remove_project_note"),
    _r("recipe", r"\b(?:recettes?|recipes?)\b", "save_recipe remove_recipe run_recipe"),
    _r("qgis_ui", r"\b(?:table attributaire|attribute table|proprietes de la couche|layer properties|symbologie native|native symbology|"
       r"(?:ouvr\w*|open|affiche\w*|show)\b .{0,12}\b(?:panneau|panel|boite|dialog|editeur de symbologie|symbology editor|toolbox|boite a outils)|"
       r"quels panneaux|which panels|what panels|themes? qgis|qgis themes?)", "qgis_capabilities control_qgis"),
    # 27/12/2026: skills no word joined (``SPARE``: only when no other rule joins one; ``designer`` before the skills of
    # the styles and of the layouts it coordinates). A tool alone is enough for one precise action (« ouvre la table
    # attributaire », « ajoute un fond de carte sombre », « passe en thème sombre »): these words ask for more.
    _r("qgis_window", r"\b(?:interface|fenetre|window)(?: (?:de|of))? qgis\b|\bqgis(?:'s)? (?:interface|window)\b",
       "qgis_capabilities control_qgis", skill="qgis-interface"),
    _r("basemap_advice",
       r"\b(?:quel(?:le)?s?|which|what|conseill\w*|recommand\w*|recommend\w*|suggest\w*|propos\w*|chois\w*|choose|pick)\b"
       r"[^.;!?\n]{0,30}\b" + _BASEMAP + r"(?![^.;!?\n]{0,30}\b(?:dans (?:le|mon|ce) projet|in (?:the|my|this) project)\b)"
       r"|\b" + _BASEMAP + r"[^.;!?\n]{0,30}\b(?:hors[- ]ligne|offline|regiona(?:l|ux)\b|locale?s? pour)"
       r"|\b(?:offline|regional|local) (?:base ?maps?|background maps?)\b", "add_basemap", skill="basemaps"),
    _r("configure", r"\b(?:configur(?:e|er|ez|ons|ing)|parametr(?:e|er|ez|ons)|set(?:ting)? up)\b(?:-(?:moi|nous))?"
       r"(?: (?:le|mon|the|my|plugin|extension|de|correctement|properly))* filtermate\b(?! (?:panel|panneau))",
       "get_setting change_settings describe_settings", skill="configuration"),
    _r("skill_search", r"\b(?:cherch\w*|trouv\w*|recherch\w*|find|search(?: for)?|look(?:ing)? for|y a[- ]t[- ]il|existe[- ]t[- ]il|"
       r"is there|are there)\b[^.;!?\n]{0,30}\b(?:un |une |des |de |a |an |any )(?:\w+ )?(?:agent )?skills?\b",
       "search_skills", skill="find-skills"),
    _r("run_python", r"\brun_pyqgis\b|\b(?:execute[rz]?|lance[rz]?|run|execute)\b(?:-(?:le|la))?[^.;!?\n]{0,25}\b(?:pyqgis|python)\b"
       r"|\b(?:avec|with|using|en) (?:du )?pyqgis\b", "run_pyqgis", skill="pyqgis",
       not_words=r"\b(?:ecri\w*|redige\w*|write|show (?:me )?the code|montre(?:-moi)? le code|sans (?:l')?execut\w*|without running)\b"),
    _r("design_whole", r"\b(?:harmonis\w*|harmoni[sz]\w*|coordonn(?:e|er|ez|ons)|coordinat\w*|coheren\w*|consistent)\b"
       r"(?=[\s\S]*\b(?:styles?|symbolog\w*)\b)(?=[\s\S]*\b(?:mises? en page|layouts?|themes? de cartes?|map themes?)\b)"
       r"|\b(?:advanced designer workspace|atelier designer)\b", "qgis_capabilities", skill="designer"),
    _r("highlight", r"\b(?:clignot\w*|flash\w*)\b", "flash_features"),
    _r("active_layer", r"\b(?:rends .{0,25}active|make .{0,25}active|couche active|active layer)\b", "set_active_layer"),
    _r("message", r"\b(?:affiche\w* un message|show a message|message de (?:reussite|succes|erreur)|barre de qgis|qgis (?:message )?bar)\b", "show_message"),
    # --- tasks of a domain: their own words, specific enough to join the instructions
    _r("filter_zip", r"\b(?:filtre(?:r|z)?|filter)\b", "filter_and_export_zip", skill="deliver", needs="vector",
       also=r"\bzip\b"),
    _r("deliver", r"\b(?:zip|excel|google earth|collegue|colleague|bureau d'etudes|consultan\w*|prestataire|pour un client|for a client|"
       r"(?:quel|which|what) format|format .{0,15}(?:conseill|recommend))", "", skill="deliver", needs="layer",
       also=r"\b(?:export\w*|envo\w*|send|partag\w*|share|fichier|file|format|mets|put)"),
    _r("electric", r"\b(?:hta\b|\bbt\b|poste source|reseau electrique|electric(?:al)? (?:network|grid)|substations?|feeders?|depart hta|mv/lv|mt/bt|"
       r"interrupteurs?)", "", skill="electric-networks", needs="layer"),
    _r("fibre", r"\b(?:ftth|fibre optique|optical fi\w+|point de mutualisation|\bnro\b|\bsro\b|\bpm_id|cables? ftth)", "", skill="telecom-fiber",
       needs="layer"),
    _r("water", r"\b(?:reseau d'eau|water network|canalisations?|vannes?|reservoirs?|adduction|isolement|water mains?)\b", "", skill="water-networks",
       needs="layer"),
    _r("assets", r"\b(?:ouvrages?|renouvellement|inspection\w*|asset (?:management|inventory)|priorite d'intervention|maintenance)\b", "",
       skill="asset-maintenance", needs="layer"),
    # 26/12/2026: the trades of a territory and three methods of data. Each speaks by its own words (« parcelles »,
    # « zones » or « taux » alone are in every request), only in a request that studies (``_STUDY``: a filter, a style, a
    # rename of a layer of the trade needs no method), and only when no other rule speaks (``ALONE``): what brings data
    # in, draws, prints, delivers or builds a panel has its own skill, and one skill is joined.
    _r("urban", r"\b(?:(?:du|le|au|un|ce|mon|notre|son|leur|chaque) plui?|zonages?|zoning|zones? a urbaniser|documents? d'urbanisme|"
       r"urbanisme|urban planning|town planning|land[- ]use plans?|local plans?|servitudes?|easements?|emplacements? reserves?|"
       r"artificialisation|consommation d'espaces?|land take|zan)\b", "", skill="urban-planning", needs="layer",
       raw=r"\bPLU(?:i|I|m)?\b|\b[Zz]ones? [12]?AU[a-z]?\b", also=_STUDY),
    _r("land", r"\b(?:unites? foncieres?|reserves? foncieres?|gisements? fonciers?|dents? creuses?|land reserves?|vacant (?:land|lots?|plots?)|"
       r"dvf|valeurs? foncieres?|prix (?:de vente|du foncier|au m2|au metre carre)|sale prices?|price per square met\w+|"
       r"emprise au sol|taux de bati|built share|site coverage|fichiers? fonciers?|references? cadastrales?|sections? cadastrales?|"
       r"cadastral (?:references?|sections?)|land ownership|land holdings?)\b", "", skill="land-parcels", needs="layer",
       also=_STUDY),
    _r("protected", r"\b(?:znieff|zones? humides?|wetlands?|aires? protegees?|espaces? proteges?|protected areas?|reserves? naturelles?|"
       r"nature reserves?|trames? vertes?|corridors? ecologiques?|ecological corridors?|etudes? d'impact|impact (?:study|studies|assessment)|"
       r"evaluation environnementale|environmental (?:assessment|impact)|especes? protegees?|protected species|"
       r"habitats? naturels?|biodiversite|biodiversity)\b", "", skill="environment", needs="layer", also=_STUDY),
    _r("hazards", r"\b(?:inondations?|inondables?|floods?|flooding|flood(?:ed)? (?:zones?|areas?|maps?|hazards?|risks?)|floodplains?|ppr[int]?|"
       r"aleas?|submersion|crues?|feux? de forets?|incendies? de forets?|wildfires?|retrait[- ]gonflement|shrink[- ]swell|"
       r"seismes?|sismi\w+|earthquakes?|seismic|mouvements? de terrain|glissements? de terrain|landslides?|"
       r"risques? (?:naturels?|majeurs?)|natural (?:hazards?|risks?)|hazard (?:maps?|zones?|areas?)|enjeux exposes|"
       r"exposed (?:assets|buildings|people|population))\b", "", skill="natural-risks", needs="layer", also=_STUDY),
    _r("renewables", r"\b(?:photovoltai\w+|agrivolt\w+|parcs? solaires?|centrales? solaires?|fermes? solaires?|solar (?:farms?|parks?|plants?|sites?)|"
       r"eolien\w*|wind (?:farms?|turbines?|parks?|sites?)|energies? renouvelables?|renewable energ\w+|enr|zones? d'acceleration|"
       r"gisements? solaires?|postes? de raccordement|grid connection)\b", "", skill="renewable-energy", needs="layer",
       also=_STUDY),
    _r("quality", r"\b(?:qualite des? donnees|data quality|controles? qualite|quality (?:checks?|control)|geometries? invalides?|"
       r"geometries? non valides?|invalid geometr\w+|doublons?|duplicates|duplicated? (?:features|records|rows|geometries|points|"
       r"lines|polygons|entries|values|ids?)|topolog\w+|trous et (?:recouvrements|chevauchements)|"
       r"gaps and overlaps|auto[- ]?intersections?|self[- ]?intersections?|valeurs? manquantes?|missing values?|valeurs? aberrantes?|"
       r"(?:repar\w+|corrig\w+|verifi\w+|control\w+) les geometries|(?:repair|fix|check|validate) (?:the |all |these |my )?geometries)\b",
       "", skill="data-quality", needs="layer", also=_STUDY),
    _r("spatial_stats", r"\b(?:points? chauds?|hot ?spots?|cold ?spots?|clusters?|clustering|agregats? spatia\w+|autocorrelation|moran|getis|"
       r"dbscan|k-?means|densite de noyau|kernel density|plus proches? voisins?|nearest neighbou?rs?|analyse multicritere|"
       r"multi-?criteria|scores? d'aptitude|suitability|scores? ponderes?|weighted (?:overlay|scores?|sum))\b", "",
       skill="spatial-statistics", needs="layer", also=_STUDY),
    _r("indicators", r"\b(?:indicateurs?|indicators?)\b|\b(?:par habitant|per capita|per inhabitant|pour (?:100|1 ?000|10 ?000) habitants|"
       r"per (?:100|1,?000|10,?000) (?:people|inhabitants|residents))\b|\b(?:calcul\w*|comput\w*|work out|derive)\b.{0,30}"
       r"\b(?:taux|rates?|ratios?|densites?|densit(?:y|ies)|pourcentages?|percentages?|parts? de|shares? of)\b.{0,40}"
       r"\b(?:par|pour chaque|per|for each|by)\b", "", skill="indicators", needs="layer", also=_STUDY),
    # 27/12/2026: three trades more (``LATER``), and the geocoding of a table of addresses, which crosses them all
    _r("local_government", r"\b(?:collectivites?|intercommunalites?|local (?:authorit(?:y|ies)|government)|town council|"
       r"equipements? (?:publics?|communaux|sportifs|scolaires|de proximite)|(?:public|community|municipal) (?:facilit(?:y|ies)|buildings?)|"
       r"patrimoine (?:bati|communal)|batiments? (?:publics|communaux)|espaces publics|public spaces|voiries?|municipal roads?|"
       r"adressage|bpe|acces aux (?:equipements|services|commerces)|access to (?:services|facilities)|"
       r"desserte (?:en|des) (?:equipements|services))\b", "", skill="local-government", needs="layer", also=_STUDY),
    _r("mobility", r"\b(?:transports? (?:en commun|collectifs?|publics?)|public (?:transport|transit)|gtfs|"
       r"arrets? de (?:bus|car|tram\w*)|(?:bus|tram|transit) stops?|mobilites?|mobility|accidentologie|accidentalite|baac|"
       r"accidents? (?:de la route|de la circulation|routiers?|corporels?)|road (?:accidents?|crash(?:es)?|casualties)|"
       r"traffic (?:accidents?|collisions?)|(?:pistes?|reseaux?|amenagements?) cyclables?|cycle (?:lanes?|networks?|paths?))\b",
       "", skill="mobility", needs="layer", also=_STUDY),
    _r("farming", r"\b(?:agricoles?|agriculture|agricultural|farmland|farming|farm (?:parcels?|fields?)|assolements?|epandages?|"
       r"registre parcellaire|rpg|ilots? pac|(?:types? de |rotations? des )cultures?|crop(?:s| types?| fields?| parcels?| rotations?)|"
       r"forets?|forestiere?s?|forestiers?|(?<!random )forest(?:s|ry| stands?| parcels?| roads?)?|woodland|sylvicol\w*|peuplements?|"
       r"(?:spreading of |spread )?(?:manure|slurry))\b", "", skill="farming-forestry", needs="layer", also=_STUDY),
    _r("geocoding", r"\b(?:geocodage (?:inverse|par lots?)|reverse[- ]geocod\w+|(?:batch|bulk)[- ]geocod\w+|taux de geocodage|"
       r"(?:geocod|geokodier)(?![a-z]*_)\w*\b.{0,40}\b(?:adresses|addresses|adressen|table|tableau|fichier|colonne|csv|excel|liste|list|file|"
       r"column|spreadsheet)|(?:table|tableau|fichier|csv|excel|liste|list|file|spreadsheet|column|colonne)\b.{0,40}\b(?:geocod(?![a-z]*_)\w+)|"
       r"(?:adresses|addresses) .{0,30}\b(?:geocod\w+|(?:en|into|to) (?:des )?(?:points|coordonnees|coordinates))|"
       r"points (?:en|vers|into|to) (?:des |leurs? |their )?(?:adresses|addresses)|"
       r"(?:geolocalis\w+|geolocat\w+|locali[sz]\w+|locate|plot|map) (?:mes|les|ces|my|the|these) (?:adresses|addresses)|"
       r"(?:adresses?|addresses) (?:la|le|les) plus proches? (?:de chaque|des)|nearest address (?:of|to) each|"
       r"geocodific\w+ .{0,30}\b(?:direcciones|indirizzi|enderecos)|(?:adressen) .{0,30}\bgeokodier\w*)",
       "", skill="geocoding", needs="layer"),
    _r("brainstorm", r"\b(?:brainstorm\w*|aide-moi a (?:comparer|choisir)|help me (?:compare|choose|decide)|compare\w* les possibilites|compare the options|"
       r"propose\w* (?:deux|trois|plusieurs|two|three|some) (?:pistes|options|ideas|directions))", "", skill="brainstorm"),
)

_ASKING_RE = re.compile(_ASKING)
_FILTER_ZIP = re.compile(r"\b(?:filtre(?:r|z)?|filter)\b")
_ZIP = re.compile(r"\bzip\b")
_DELIVERY = re.compile(r"\b(?:export\w*|envoi\w*|envoy\w*|send|deliver|partag\w*|share)\b")
_SOURCE_SETTINGS_ONLY = re.compile(
    r"(?:^|[.!?;\n])\s*(?:(?:montre|affiche)(?:-moi)? (?:seulement|juste|uniquement) "
    r"(?:la configuration|les reglages|les parametres) des sources|"
    r"(?:only|just) (?:show|display)(?: me)? (?:the )?source settings|"
    r"(?:show|display)(?: me)? (?:only|just) (?:the )?source settings)\s*(?=$|[.!?;\n])"
)
_CATALOGUE_FALLBACK = re.compile(
    r"\b(?:fallback|a defaut|en repli|si (?:ce millesime|cette edition|l'annee|le catalogue) "
    r"(?:manque|ne repond pas|est indisponible)|if (?:the |that )?(?:year|edition|catalogue|catalog) "
    r"(?:is missing|is unavailable|does not respond))\b"
)
_FILE_PORTAL_NAMES = re.compile(r"\b(data[ .]?gouv(?:\.fr)?|open ?data ?soft|ckan)\b")
_REPORT_REQUEST_START = r"^\s*(?:/[\w-]+\s+)?"
_REPORT_READ = re.compile(_REPORT_REQUEST_START + r"(?:lis|lisez|verifie|verifiez|consulte|inspecte|donne|indique|"
                          r"resume|read|check|inspect|give|tell|summarize)\b")
_REPORT_GUIDE = re.compile(_REPORT_REQUEST_START + r"(?:guide-moi|aide-moi|guide me|help me)\b")
_REPORT_FACTS = re.compile(r"[.!?;]\s*(?:donne|indique|give|tell me)\s+(?:la source|les sources|le resultat|"
                           r"les resultats|the source|the results|the checked values)\b")
_REPORT_SKIP_READ = re.compile(r"\b(?:ne (?:lis|lisez|consulte|consultez|verifie|verifiez|inspecte) pas|"
                               r"sans (?:lire|consulter|verifier)|(?:do not|don't) (?:read|check|inspect)|"
                               r"without (?:reading|checking|inspecting))\b")
_COMPILED: Dict[str, Tuple[Optional[re.Pattern], ...]] = {}


def requested_read_tools(text: str) -> set[str]:
    """Recognize explicit navigation, a recorded output, or a dated search with a named fallback."""
    clean = plain(text[:MAX_TEXT])
    tools = set()
    if _SOURCE_SETTINGS_ONLY.search(clean):
        tools.add(SHOW_SETTINGS_LINK)
    output = re.search(r"\b(?:couche|layer|sortie|output|execution|run)\b", clean)
    if output and re.search(_PROCESSING_HISTORY_WORDS, clean):
        tools.add("processing_history")
    if _CATALOGUE_FALLBACK.search(clean) and re.search(r"\b[1-9][0-9]{3}\b", clean):
        portals = {re.sub(r"\.fr$|[ .]", "", name) for name in _FILE_PORTAL_NAMES.findall(clean)}
        if len(portals) == 2:
            tools.add(SEARCH_DATASETS)
    return tools


def requested_report_layer(text: str, layers: Mapping[str, str]) -> str:
    """Resolve an explicitly named report output only when it matches one project layer."""
    quotes = str.maketrans('«»“”', '""""')
    clean = plain(text[:MAX_TEXT]).translate(quotes).strip()
    reading = _REPORT_READ.search(clean) or (_REPORT_GUIDE.search(clean) and _REPORT_FACTS.search(clean))
    if not reading or _REPORT_SKIP_READ.search(clean):
        return ""
    matches = []
    for layer_id, name in layers.items():
        if not name or not name.strip():
            continue
        label = re.escape(plain(name).translate(quotes))
        quoted = rf"(?P<quote>[\"'\x60])\s*{label}\s*(?P=quote)"
        end = r"(?=$|\s*[,.;!?\n]|\s+(?:importee?|produite?|materialisee?|imported|generated)\b)"
        after = rf"\b(?:couche|layer|sortie|output)\s+(?:{quoted}|{label}{end})"
        before = rf"(?:{quoted}|\b(?:the|this|that)\s+{label})\s+(?:layer|output)\b"
        if re.search(after, clean) or re.search(before, clean):
            matches.append(layer_id)
    return matches[0] if len(matches) == 1 else ""


def wants_filtered_zip(text: str) -> bool:
    words = plain(text[:MAX_TEXT])
    return bool(_FILTER_ZIP.search(words) and _ZIP.search(words) and _DELIVERY.search(words)
                and not _QUESTION.search(words) and not _ASKING_RE.search(words))


# --- the same tasks in German, Spanish, Italian and Portuguese ---------------------------------------------------------
# The rules above read French and English, the languages the requests were measured in; the interface speaks 34 (audit of
# 23/12/2026, C4). Here, by the key of its rule, what says a task that has a skill. Read only when no rule of above spoke:
# a request they understand goes as it did. As ``plain`` writes the words: no accent (« höhenlinien » is « hohenlinien »).
# A request in French or in English that calls for no rule is read here too: verbs in the forms of an order, never their
# stem (« crea » is in « create », « import » in « importantes », « mach » in « machine »), and a noun is no verb
# (« puntos de carga »).
_ADD_ELSEWHERE = (r"\b(?:hinzufug(?:en|e)|fuge?|lade|laden|herunterladen|importiere?n?|^hol(?:en)?|hole?n? (?:mir|uns|sie|die|den|das|alle|bitte)|"
                  r"anad(?:e|a|ir|eme|enos)|agreg(?:a|ar|ue|ame)|(?<!de )(?<!la )(?<!una )(?<!carga [yeo] )(?:carga|descarga)(?:r|me)?|"
                  r"(?:car|descar)gue|(?<!no )(?<!non )(?<!nao )importa(?:r|re|me|mi)?|importe (?:o|a|os|as)|"
                  r"aggiung(?:i|ere|imi|a)|(?<!di )(?<!la )(?<!una )(?:carica|scarica)(?:re|mi)?|"
                  r"adicion(?:e|a|ar)|(?:des)?carreg(?:a|ar|ue)|baix(?:e|ar|a (?:o|a|os|as))|acrescent(?:e|a|ar))\b.{0,60}")
# The panel is what is made: only what may stand between a verb and its object (not « una capa con un panel »).
_MAKE_ELSEWHERE = (r"\b(?:erstell(?:e|en)?|mach(?:e|en)?|baue?n?|crea(?:r|re|me|mi|nos)?|cree|cria(?:r)?|crie|prepar(?:a|ar|are|e|ame|ami)|haz(?:me)?|"
                   r"hacer|fai|fammi|fare|faca|fazer|monta(?:r|re|me)?|mochte|brauche|will|quiero|quisiera|necesito|vorrei|voglio|quero|queria|preciso de)"
                   r"(?: (?:mir|uns|bitte|doch|me|ein\w*|das|den|un|uno|una|um|uma|el|il|o|neue\w*|nuev[oa]|nuovo|novo|otro|altro|outro|weitere\w*|"
                   r"kleine\w*|pequeno|piccolo))* ")


def _brought(named: str) -> str:
    """Something ``named`` is asked for; a German verb may come after it (« den Kataster als WFS hinzufügen »)."""
    return _ADD_ELSEWHERE + named + "|" + named + r".{0,60}\b(?:hinzufugen|herunterladen|importieren|einfugen)\b"


ELSEWHERE: Mapping[str, str] = {
    "crs_advice": (r"\b(?:welche\w*|beste\w*|passende\w*) (?:projektion|kbs)\b|"
                   r"\b(?:que|(?:cual (?:es |seria )?)?(?:la |el )?mejor|cual(?: es)?(?: la| el)?) (?:proyeccion|src)\b|"
                   r"\bche proiezione\b|\b(?:(?:quale (?:e |sarebbe )?)?(?:la |il )?migliore?|quale(?: e)?(?: la| il)?) (?:proiezione|src)\b|"
                   r"\b(?:que|(?:qual (?:e |seria )?)?(?:a |o )?melhor|qual(?: e)?(?: a| o)?) (?:projecao|src)\b"),
    "style": (r"\beinfarb(?:en|e|t|ung)\b|\bfarben? (?:die|den|das|alle|jede\w*|mir)\b|\bfarbe .{2,80}\bein\W*$|\bfarbig dar\w*|\bsymbolisier\w*|"
              r"\bsimbologi[ae]\w*|\bsimboliza(?:r|cion)?\b|\b(?:pinta|pinte|colora) (?:los|las|el|la|os|as|o|a|i|gli|le|il|de|di|en|em|com|con)\b|"
              r"\b(?:colorea(?:r)?|coloree|colorare|colorir|pintar)\b"),
    "cartogram": r"\b(?:kartogramm|cartogramm|anamorfosi|anamorfosis|sechseck(?:karte|raster|gitter))\w*",
    "contours": r"\b(?:hohenlinien|curvas de nivel|curve di livello|isolinee)\b",
    "relief": r"\b(?:schummerung|gelandeschummerung|ombreggiatura|sombreado del (?:relieve|terreno)|relieve sombreado|relevo sombreado)\b",
    "layout_make": (r"\b(?:drucklayout|kartenlayout|drucklayouts|composicion de impresion|composicion de mapa|maquetacion|"
                    r"composizione di stampa|composicao de impressao)\b"),
    "print_ready": (r"\bdruckfertig\w*|\bzum (?:aus)?drucken\b|\blist[oa]s? para imprimir\b|\bpront[oaie] (?:per la stampa|da stampare)\b|"
                    r"\bpront[oa]s? para (?:imprimir|impressao)\b"),
    "atlas": r"\b(?:eine seite pro|una pagina por|una pagina per|uma pagina por)\b",
    "panel_make": _MAKE_ELSEWHERE + r"(?:panel|pannello|painel|bedienfeld)\b(?! (?:solar|fotovolt)\w*)",
    "dashboard_asked": r"\b(?:tablero de (?:mando|control)|cuadro de mandos?|cruscotto|painel de controle)\b",
    "infographic": r"\binfogra[fp]\w*",
    "service": _brought(r"\b(?:wfs|wms|wmts|inspire|kataster\w*|catastr\w*|catasto|catastal\w*|cadastr\w*)\b"),
    "imagery": r"\b(?:satellitenbild\w*|imagen(?:es)? (?:de )?satelit\w*|immagin[ei] satellitar[ei]|image(?:m|ns) (?:de )?satelite)\b",
    "elevation": _brought(r"\b(?:dgm|mdt|mde|dtm|gelandemodell|hohenmodell|modelo digital|modello digitale)\b"),
    "osm": _brought(r"\b(?:openstreetmap|osm)\b"),
    "processing": (r"\b(?:puffer|pufferzone\w*|zona de influencia|area de influencia|zona cuscinetto|verschneid\w*|disolver|"
                   r"dissolver|dissolvi|zonenstatistik\w*|estadisticas? zonal\w*|statistic\w* zonal\w*|estatisticas? zona\w*)\b"),
    "field_calc": r"\b(?:neues feld|berechnetes feld|nuevo campo|campo calculado|nuovo campo|campo calcolato|novo campo)\b",
    "form": (r"\b(?:formulare?s?|formularios?|pflichtfeld\w*|auswahlliste|campo obligatorio|lista desplegable|"
             r"campo obbligatorio|menu a tendina|scheda di inserimento|campo obrigatorio|lista suspensa)\b"),
    "model": r"\b(?:verarbeitungsmodell\w*|modelo de procesamiento|modello di processing|modelo de processamento)\b",
    "deliver": (r"\b(?:schicke?n?|verschicke?n?|sende|senden|manda(?:r|re|me|mi)?|envia(?:r|me)?|envie|entregar|entregue|comparte|compartir|"
                r"invia(?:re|mi)?|consegnare|condividi|condividere|partilhar?|compartilhar?)\b.{0,80}"
                r"\b(?:kunden?|kundin|kolleg(?:en|in)|clientes?|clienti|colegas?|collega|colleghi)\b|"
                r"\b(?:fur (?:einen|den|meinen|unseren)|para (?:un|el|mi|um|o|meu|o meu)|per (?:un|il|il mio)) (?:kunden|kollegen|cliente|colega|collega)\b"),
    "electric": r"\b(?:stromnetz\w*|umspannwerk\w*|red electrica|rete elettrica|rede eletrica|subestacion\w*|subestac\w*|sottostazion\w*)\b",
    "fibre": r"\b(?:glasfaser\w*|fibra optica|fibra ottica)\b",
    "water": r"\b(?:wassernetz\w*|trinkwasser\w*|red de agua|rete idrica|rede de agua)\b",
    "urban": (r"\b(?:bebauungspl\w+|flachennutzungspl\w+|bauleitpl\w+|planeamiento urbanistico|plan de ordenacion|"
              r"piano regolatore|piano urbanistico|plano diretor)\b"),
    "protected": (r"\b(?:schutzgebiet\w*|naturschutz\w*|feuchtgebiet\w*|espacios? protegidos?|areas? protegidas?|humedal(?:es)?|"
                  r"aree protette|area protetta|zone umide|zonas? humidas?)\b"),
    "hazards": (r"\b(?:hochwasser\w*|uberschwemmung\w*|waldbrand\w*|inundacion(?:es)?|zonas? inundables?|incendios? forestales?|"
                r"alluvion[ei]|inondazion[ei]|incendi boschivi|inundacoes|incendios? florestais)\b"),
    "renewables": (r"\b(?:windpark\w*|windkraft\w*|solarpark\w*|photovoltaik\w*|parques? eolicos?|parques? solares?|"
                   r"parco eolico|parchi eolici|impiant[oi] fotovoltaic[oi]|energias? renovables?|energie rinnovabili|"
                   r"energias? renovaveis)\b"),
    "quality": (r"\b(?:datenqualitat|ungultige\w* geometrien?|duplikate\w*|calidad de (?:los )?datos|geometrias? (?:no validas?|invalidas?)|"
                r"duplicados|qualita dei dati|geometrie non valide|duplicati|qualidade dos dados)\b"),
}
# 27/12/2026: the trades of ``LATER`` in German, Spanish, Italian and Portuguese
ELSEWHERE.update({
    "local_government": (r"\b(?:kommunal\w*|gemeindeverwaltung\w*|equipamientos? (?:publicos?|municipales?)|edificios? municipales?|"
                         r"attrezzature pubbliche|edifici comunali|equipamentos? (?:publicos?|municipais)|autarquia\w*)\b"),
    "mobility": (r"\b(?:offentliche\w* (?:verkehr|nahverkehr)\w*|opnv|haltestellen?|verkehrsunfall\w*|transporte publico|"
                 r"accidentes? de trafico|trasporto pubblico|incidenti stradali|transportes? publicos?|acidentes de (?:transito|viacao))\b"),
    "farming": (r"\b(?:landwirtschaft\w*|forstwirtschaft\w*|ackerflach\w*|waldbestand\w*|parcelas? agricolas?|cultivos?|"
                r"explotacion(?:es)? agrarias?|particelle agricole|colture|boschi|parcelas? florestai?s|culturas agricolas)\b"),
})
_QUESTION_ELSEWHERE = re.compile(r"^\W*(?:welche\w*|was|wie(?: viele)?|warum|gibt es|que|cual(?:es)?|cuant\w*|por que|hay|quale|quali|quant\w*|"
                                 r"perche|come|c'e|ci sono|qual|quais|como|existe\w*)\b")
# « Kannst du … ? », « ¿Puedes … ? »: an order put politely, its question mark asks for nothing
_POLITE_ELSEWHERE = re.compile(r"^\W*(?:(?:kannst|konntest|wurdest) du|(?:konnen|konnten|wurden) sie|puedes?|podrias?|puoi|potresti|"
                               r"potrebbe|(?:voce )?pode(?:s|ria|rias)?)\b")
_ASKING_ELSEWHERE = re.compile(r"\b(?:ohne|sin|senza|sem)\b.{0,20}\b(?:andern|zu andern|cambiar|modificar\w*|modificare|alterar|mudar)\b|"
                               r"\b(?:schlage?n? (?:mir|uns|bitte|doch|etwas)|vorschlag\w*|vorzuschlagen|empfiehl\w*|empfehl\w*|propon\w*|"
                               r"sugier\w*|recomiend\w*|aconsej\w*|sugger\w*|consiglia(?:mi|re)?|mi consigli|raccomand\w*|sugir\w*|"
                               r"recomend\w*|compara\w*|vergleich\w*|confront\w*)\b")


def _asks(text: str, elsewhere: bool) -> bool:
    """The request asks for advice, not for the task. ``elsewhere``: no rule in French or English spoke."""
    if _POLITE_ELSEWHERE.search(text) is not None:
        text = text.rstrip(" ?")
    return _ASKING_RE.search(text) is not None or (elsewhere and _ASKING_ELSEWHERE.search(text) is not None)


_COMPILED_ELSEWHERE: Dict[str, re.Pattern] = {}


def _elsewhere(text: str) -> List[Tuple[int, Rule]]:
    """The rules the words of ``ELSEWHERE`` call for, each with its place in the request."""
    if not _COMPILED_ELSEWHERE:
        _COMPILED_ELSEWHERE.update((key, re.compile(words)) for key, words in ELSEWHERE.items())
    found = []
    for rule in RULES:
        pattern = _COMPILED_ELSEWHERE.get(rule.key)
        match = pattern.search(text) if pattern is not None else None
        if match is not None:
            found.append((match.start(), rule))
    return found


def _compiled(rule: Rule) -> Tuple[Optional[re.Pattern], ...]:
    got = _COMPILED.get(rule.key)
    if got is None:
        got = tuple(re.compile(text) if text else None for text in (rule.words, rule.raw, rule.also, rule.not_words))
        _COMPILED[rule.key] = got
    return got


def _hit(rule: Rule, text: str, raw: str, section: str) -> int:
    """Where in the request the rule speaks first (its place, to order the rules), -1 when it does not speak."""
    if rule.section and section != rule.section:
        return -1
    words, raw_words, also, not_words = _compiled(rule)
    found = -1
    for pattern, source in ((words, text), (raw_words, raw)):
        match = pattern.search(source) if pattern is not None else None
        if match is not None and (found < 0 or match.start() < found):
            found = match.start()
    if found < 0 or (also is not None and not also.search(text)) or (not_words is not None and not_words.search(text)):
        return -1
    return found


def _met(need: str, facts: Facts) -> bool:
    """The project holds what a skill needs to be of use."""
    if need == "layer":
        return facts.layers > 0
    if need == "source":
        return bool(facts.sources)
    return not need or need in facts.kinds


@dataclass(frozen=True)
class _Worked:
    """Where a request asks for panels worked out with the user (``_worked_out``)."""

    start: int  # of the words that ask for it
    made: int = -1  # of the verb that makes the panel (or of its article), -1 for a panel that is there
    panel: int = -1  # of the word « panneau », « dashboard »
    read: int = -1  # end of « analyse le projet », when the panels come from that reading
    design: bool = False  # a verb of design (``_TOGETHER``)


def _is_asked(clean: str, start: int, made: int, panel_end: int) -> bool:
    """The words found at ``start`` are an order to work a panel out: they are not refused (``_REFUSED``), the panel is
    not there already (``_THERE_IS``), what it holds is not said (``_PANEL_CONTENT``). ``made``, ``panel_end``: -1 for none."""
    for place in {start, made} - {-1}:
        if _REFUSED.search(clean, max(0, place - 80), place) is not None:
            return False
    if made >= 0 and _THERE_IS.search(clean, max(0, made - 40), made) is not None:
        return False
    return panel_end < 0 or _PANEL_CONTENT.match(clean, panel_end) is None


def _asked_first(clean: str, ways: Sequence[re.Pattern], design: bool = False) -> Optional[_Worked]:
    """The first words of ``clean`` that ask for it in one of ``ways``, None when none do."""
    found = None
    for way in ways:
        match = way.search(clean)
        while match is not None:
            said = match.groupdict()
            made = match.start("made") if said.get("made") is not None else -1
            panel, panel_end = match.span("panel") if said.get("panel") is not None else (-1, -1)
            if _is_asked(clean, match.start(), made, panel_end):
                if found is None or match.start() < found.start:
                    found = _Worked(match.start(), made, panel, design=design)
                break
            match = way.search(clean, match.start() + 1)
    return found


_ONE_PANEL = re.compile(_PANEL)
_SUGGESTED = re.compile(r"(?:propos|sugger|suggest|recomm|offer)")


def _only_pointed(clean: str, reading: re.Match, made: re.Match) -> bool:
    """One layer looked at, then one panel made: a precise order (« Regarde la couche des routes et crée un panneau
    Routes »), where « regarde mes données et propose-moi un tableau de bord » reads to choose."""
    return (reading.group("looked") is not None and reading.group("what") in ("couche", "layer")
            and _ONE_PANEL.match(clean, made.start("panel")) is not None
            and _SUGGESTED.match(clean, made.start("made")) is None)


def _read_then_made(clean: str) -> Optional[_Worked]:
    """« Analyse le projet et propose-moi un tableau de bord »: a reading asked, then what is made of it, less than 300
    characters after it (a request dictated has no full stop)."""
    readings = [match for match in _READING.finditer(clean)
                if _REFUSED.search(clean, max(0, match.start() - 80), match.start()) is None]
    for made in _THEN_MADE.finditer(clean) if readings else ():
        verb = made.start("made")
        since = max(verb - 300, max(clean.rfind(mark, 0, verb) for mark in ";!?\n") + 1)
        reading = next((match for match in readings if since <= match.end() <= verb
                        and not _only_pointed(clean, match, made)), None)
        if reading is not None and _is_asked(clean, verb, verb, made.end("panel")):
            return _Worked(reading.start(), verb, made.start("panel"), read=reading.end())
    return None


def _worked_out(clean: str) -> Optional[_Worked]:
    """Where ``clean`` asks for panels to be worked out with the user, None when it does not: by a verb of design first
    (``_TOGETHER``), then by the first of the four other ways."""
    design = _asked_first(clean, _DESIGNED_RE, design=True)
    if design is not None:
        return design
    found = [way for way in (_asked_first(clean, _FITTING_RE), _read_then_made(clean)) if way is not None]
    return min(found, key=lambda way: way.start) if found else None


# What starts another clause after « analyse le projet »
_NEXT_CLAUSE = re.compile(r"[,.:]|\b(?:et|and|puis|then|ensuite|je (?:veux|voudrais|souhaite)|i (?:want|need|would))\b")
_MADE_PANEL = re.compile(_MADE + _THE_PANEL)
# The rules that name what a request is about, not something to do before the panels: « analyse mes données, surtout le
# réseau d'eau, et propose un tableau de bord »
_SUBJECTS = ALONE | {"electric", "fibre", "water", "assets"}


def _studio_placed(clean: str, spoken: List[Tuple[float, Rule]], asked: Sequence[Rule]) -> List[Tuple[float, Rule]]:
    """``spoken`` with the conversation of the panels where it belongs, or without it (review of 26/12/2026).

    A verb of design speaks from the start, as before (``_TOGETHER``). The other ways speak where their words stand,
    just before the first rule that would make panels at once: what the request asks first keeps its skill (« Ajoute les
    bâtiments depuis OSM, puis construisons un tableau de bord »). Where a rule that says more of the panel speaks
    (``_MORE_PRECISE``), they do not.
    Follow-up of 26/12/2026: what is asked between a reading and the panels is asked first too (« Regarde la couche des
    routes, colore-la par type et fais un tableau de bord »), and so is a panel ordered with what it holds. « Construisons
    un tableau de bord, qu'en penses-tu ? » judges no panel that is there."""
    studio = next((rule for _place, rule in spoken if rule.key == "panel_studio" and rule not in asked), None)
    if studio is None:
        return spoken
    others = [(place, rule) for place, rule in spoken if rule is not studio]
    found = _worked_out(clean)
    if found is None:
        return others
    if found.design:
        return [(0 if rule is studio else place, rule) for place, rule in spoken]
    if found.made >= 0 and any(rule.key == "panel_review" for _place, rule in others):
        review = _reviewed(clean)
        if review is not None and review.group("judged") is not None and review.start() == found.panel:
            others = [(place, rule) for place, rule in others if rule.key != "panel_review"]
    if any(rule.key in _MORE_PRECISE for _place, rule in others):
        return others
    first = found.start
    if found.read >= 0:
        clause = _NEXT_CLAUSE.search(clean, found.read, found.made)
        if clause is not None and any(clause.start() < place < found.made and rule.skill not in ("", "modules")
                                      and rule.key not in _SUBJECTS for place, rule in others):
            first = found.made
    makes = [place for place, rule in others if rule.skill == "modules" and place >= 0]
    if makes and min(makes) < first and not any(_PANEL_CONTENT.match(clean, match.end()) for match in
                                                _MADE_PANEL.finditer(clean, 0, first)):
        first = min(makes)
    return others + [(first - 0.5, studio)]


def _reviewed(clean: str):
    """The first words of ``clean`` that judge a custom panel (a match of ``_REVIEWED_RE``), None when none do."""
    for match in _REVIEWED_RE.finditer(clean):
        if match.group("judged") is not None:
            word = _PANELS_RE.match(clean, match.start())
        else:
            word = None
            for word in _PANELS_RE.finditer(clean, match.start(), match.end()):
                pass  # the last one: the panel the verb judges, after its name in English
        if word is None:
            continue
        before = clean[max(0, word.start() - 60):word.start()]
        if _OF_QGIS.search(before) is not None:
            continue
        if _OF_THE_WORLD.match(clean, word.end()) is not None and _OWN.search(before) is None:
            continue
        return match
    return None


def _layout_place(clean: str, judged: bool) -> float:
    """Where ``clean`` asks how a custom panel that is there is laid out (``_ARRANGED``), -1 when it does not.

    ``judged``: the request asks for a review (« Mon panneau est en vrac, relis-le »): what is wrong with the panel is
    then what the review starts from, not an order to lay it out. « Dans le panneau Sites, mets les chiffres côte à
    côte » speaks from the panel it names first: the rule of what a panel holds speaks there too, and says less."""
    clean = _ROW_ID.sub(r"\1_\2", clean)  # « m1.w3 » ends no sentence (nothing moves: as many characters)
    for match in _ARRANGED_RE.finditer(clean):
        if judged and match.group("untidy") is not None:
            continue
        opened = max(clean.rfind(mark, 0, match.start()) for mark in ".;!?\n") + 1
        closed = min([place for place in (clean.find(mark, match.end()) for mark in ".;!?\n") if place >= 0] or [len(clean)])
        before, sentence = clean[opened:match.start()], clean[opened:closed]
        # The widgets of a form, of a raster and of a point cloud have a skill of their own (``panel_coverage``): said
        # anywhere, unless the sentence names a custom panel, which then says whose widgets they are
        around = sentence if _PANELS_RE.search(sentence) is not None else clean
        if _FORM_WORDS.search(around) is not None or re.search(_COVERAGE, around) is not None:
            continue
        if _makes_first(before, match.group()) or _NEW_PANEL.search(sentence) is not None or _refused(before, match.group()):
            continue
        after = max([0] + [cut.end() for cut in _AFTERWARDS.finditer(before)])
        clause = max([after] + [cut.end() for cut in re.finditer(r"[,:]", before)])
        ends = match.end() - opened
        following = re.search(r",|\b(?:et|and|puis|then)\b", sentence[ends:ends + 40])  # « … et trie la liste » is another order
        if _NOT_ON_SCREEN.search(sentence, clause, ends + (following.start() if following is not None else 40)) is not None:
            continue
        if match.group("alone") is None and not _of_filtermate(sentence) or _ON_A_ROOF.search(sentence) is not None:
            continue
        named = re.search(_IN_PANEL + r"[^.;:!?,\n]{0,30},? (?:[^\s,]+ ){0,4}$", before[after:])
        return opened + after + named.start() if named is not None else match.start()
    return -1


def _makes_first(before: str, arranged: str) -> bool:
    """Whether ``before``, what stands in its sentence before the words ``arranged`` of a layout, makes a panel or a widget:
    not when it is done already, refused, or when what is made is the layout itself (« propose une meilleure disposition »)."""
    for made in _MADE_BEFORE.finditer(before):
        if _NOT_MADE.search(before[:made.start()]) is not None or _AFTERWARDS.search(before, made.end()) is not None:
            continue
        if re.match(_LAID_OUT, arranged) is not None and _LAYOUT_MADE.match(before[made.start():]) is not None:
            continue
        return True
    return False


def _refused(before: str, arranged: str) -> bool:
    """Whether ``before`` refuses what the words ``arranged`` say (« sans changer la disposition de mon panneau »)."""
    refusal = _NOT_TOUCHED.search(before)
    if refusal is None or _COMPLAINT.search(before, refusal.start()) is not None:
        return False
    # « N'ajoute rien et réorganise les widgets », « sans rien supprimer réorganise… »: an order of its own
    ordered = re.match(_ARRANGES + "|" + _PUTS + "|" + _SHOWS_AS, arranged) is not None and _INFINITIVE.match(arranged) is None
    return not (ordered and (_ONLY_WITHOUT.search(before, refusal.start()) is not None
                             or re.search(r"\b(?:et|and|mais|but|just|juste)\b", before[refusal.start():]) is not None))


def _of_filtermate(sentence: str) -> bool:
    """Whether ``sentence`` names a custom panel, or widgets and no panel at all: not only one of QGIS (the bookmarks),
    a layer of panels or a board along a road."""
    found = False
    for panel in _PANELS_RE.finditer(sentence):
        found = True
        before = sentence[max(0, panel.start() - 60):panel.start()]
        if _OF_QGIS.search(before) is not None or _OTHER_PANEL_BEFORE.search(before) is not None:
            continue
        if _OTHER_PANEL_AFTER.match(sentence, panel.end()) is not None:
            continue
        if _OF_THE_WORLD.match(sentence, panel.end()) is not None and _OWN.search(before) is None:
            continue
        return True
    return not found and re.search(r"\bwidgets?\b", sentence) is not None


def _review_place(clean: str, position: int, named: bool) -> float:
    """Where the review of a panel speaks in ``clean``, -1 when it does not (``position``: where its rule matched).

    Where it is asked, so that what is asked before it keeps its skill: « Crée un panneau Zones avec une liste, puis
    relis-le » makes the panel first, « Ajoute les bâtiments depuis OSM puis relis mon panneau » adds them first.
    Before everything (-0.5) when nothing is asked before it (``_ONLY_STATED``): « Le style des couches est fini.
    Relis mon panneau Sites ». Said after its panel (« Mon tableau de bord, qu'en penses-tu ? »), it speaks at the
    word « panneau »: its rule stands in ``RULES`` before those that speak there and name nothing to do. At the start
    when a design comes after it, since panel_studio speaks from the start: « Stp, relis mon tableau de bord et
    améliore-le » reads first. And of a panel or a widget its menu named (``named``), when the words of the user are
    nothing but the judgment (``_REVIEW_ALONE``).
    """
    if position < 0:
        return 0 if named and _REVIEW_ALONE.match(clean) is not None else -1
    match = _reviewed(clean)
    if match is None:
        return -1
    judged = match.group("judged") is not None
    if _ONLY_STATED.match(clean[:match.start("judged") if judged else match.start()]) is not None:
        return -0.5
    design = _worked_out(clean)
    return 0 if design is not None and match.start() <= design.start else match.start()


# Where a request may turn from one thing to the next. « et », « and » take a verb after them; « puis », « then » also
# an object alone (« puis un panneau pour les suivre »).
_TURNS = re.compile(r"(?:[.;,!\n]\s*)?\b(?:(?P<then>puis|ensuite|apr[eè]s quoi|then|afterwards)|et|and)\b"
                    r"(?:\s+(?:puis|ensuite|enfin|then|also|aussi)\b)?", re.IGNORECASE)
_ORDER_PANEL = (r"(?:(?:cree[rz]?|fais|faites|fai(?:re)?|construis\w*|monte[rz]?|prepare[rz]?|genere[rz]?|ajoute[rz]?|"
                r"create|make|build|set up|add)(?:-(?:moi|nous))?(?: (?:me|us))?\s+)")
_NEW_ONE = r"(?:(?:un|une|des|a|an|some)\s+(?:(?:nouveau|nouvelle|new|petit|small)\s+)?)"
_PANEL_NEXT = re.compile(r"\s*(?P<verb>" + _ORDER_PANEL + r")?" + _NEW_ONE + r"(?:" + _PANEL + r"|" + _SEVERAL_PANELS
                         + r"|(?:dashboards?|tableaux?[ -]de[ -]bords?)\b" + _NOT_ELSEWHERE + r")"
                         r"(?! (?:de signalisation|publicitaires?|routiers?|d'affichage|indicateurs?)\b)")
_STYLE_NEXT = re.compile(r"\s*(?:(?:colore|colorie|symbolise|stylise)[rz]?(?:-les|-la|-le)?\b|colou?r\b|style (?:them|it|the)\b|"
                         r"(?:mets|met|passe)(?:-les|-la|-le)? en (?:rouge|vert|bleu|gris|jaune|orange|noir|violet|rose)\b|"
                         r"(?:make|paint|draw) (?:them|it) (?:in )?(?:red|green|blue|grey|gray|yellow|orange|black|purple|pink)\b|"
                         r"(?:applique|apply)\b.{0,15}\bstyle\b)")
# The skills of what a request starts with: data brought in, and the study of a trade or of a method
_BROUGHT = frozenset({"open-data", "openstreetmap", "datasets"})
_STUDIED = frozenset(rule.skill for rule in RULES if rule.key in _SUBJECTS)
_PANEL_SKILLS = ("modules", "panel-studio")
# A trade named with nothing asked of it but what follows (« zones humides sous l'emprise, puis un panneau »)
_NAMED_ONLY = re.compile(r"^\W*(?:(?:les|des|le|la|mes|the|my)\s+|l')?$")


def _joined_weight(name: str) -> int:
    """Characters the instructions of ``name`` add to a request, the same in the published plugin, which holds a
    reference in their place (core/agent/served.py)."""
    skill = SKILLS.get(name)
    return length(escaped(skill_text(skill.body))) if skill is not None else 0


def _trade_of(head: str) -> str:
    """The skill of the trade ``head`` studies, or names and says nothing to do with; "" for none. Read where
    ``decide`` joins no skill to ``head``: a tool named there (« Identifie les zones inondables ») hides the trade."""
    clean = plain(head)
    for rule in RULES:
        if rule.key not in _SUBJECTS:
            continue
        if _hit(rule, clean, head, "") >= 0:
            return rule.skill
        words, raw_words = _compiled(rule)[:2]
        for match in (words.search(clean) if words else None, raw_words.search(head) if raw_words else None):
            if match is not None and _NAMED_ONLY.match(plain(match.string[:match.start()])) is not None:
                return rule.skill
    return ""


def _two_parts(text: str, facts: Facts, held: Mapping[str, object], skills: Collection[str], loaded: Collection[str],
               worked: bool) -> Tuple[str, ...]:
    """The two skills of a request that asks for two things one after the other: the study of a trade or data brought
    in, then a new panel; data brought in, then its colours. () for any other request. Only the first such turn is read.
    ``worked``: the panels are worked out with the user (the skill of the conversation, not that of the panels)."""
    for turn in _TURNS.finditer(text):
        head, tail = text[:turn.start()], plain(text[turn.end():])
        panel = _PANEL_NEXT.match(tail)
        if panel is not None and _OF_THE_WORLD.match(tail, panel.end()) is not None:
            panel = None  # a road sign, a board
        if panel is not None and (panel.group("verb") or turn.group("then")):
            second, need = "panel-studio" if worked else "modules", "vector"
        elif _STYLE_NEXT.match(tail) is not None:
            second, need = "cartography", "layer"
        else:
            continue
        before = decide(head, facts, held, skills=skills, loaded=loaded, two=False).skills
        first = before[0] if before else _trade_of(head) if panel is not None else ""
        if (first in _BROUGHT or panel is not None and first in _STUDIED) and _met(need, facts) and all(
                name in skills and name not in loaded for name in (first, second)):
            return first, second
        return ()
    return ()


def decide(text: str, facts: Facts, held: Mapping[str, object], *, skills: Collection[str] = (),
           loaded: Collection[str] = (), weigh=None, rules: Collection[str] = (), two: bool = True) -> Offer:
    """What the request ``text`` brings: the tools to offer among those ``held`` back, the skills to join.

    ``held``: the names of the tools the conversation holds back (mapped to their ``ToolSpec``, which says whether it only
    reads, for the mode that only answers). ``skills``: the skills that may be joined (one from elsewhere is never among
    them). ``loaded``: those the conversation has. ``weigh``: the characters a tool adds to a request
    (``session.tool_weight``), None for no limit on them. ``rules``: the keys of rules the request calls for whatever
    its words, in any language (« Try it on this project » of the welcome of AGENT asks for ``dashboard_asked``, a
    request of its list for ``example:<key>``, given with ``text`` holding only what the user wrote around it): spoken
    first, their skill joined even to words that ask for advice. ``two`` False: what one skill alone would be joined,
    as ``_two_parts`` reads the start of a request."""
    text = text[:MAX_TEXT]
    asked = [_BY_EXAMPLE[key] for key in rules if key in _BY_EXAMPLE] + [rule for rule in RULES if rule.key in rules]
    words = text.split()
    ordered = _PLAN_ORDER_RE.match(plain(text)) is not None  # « Build » on the card of a plan (``_PLAN_ORDERS``)
    if ordered:
        text = _PLAN_TITLES.sub(" ", text)
    # 26/12/2026: what « Ask the agent about … » named (``NAMED``): a request whatever the number of its words
    # (Chinese and Japanese write without spaces)
    whole = plain(text)
    named = [rule for rule in RULES if rule.key in NAMED and _hit(rule, whole, text, facts.section) >= 0]
    if not asked and ((len(words) < MIN_WORDS and not named and not ordered) or text.lstrip().startswith("/")):
        return Offer()
    head = _NAMED_FIRST.match(text) if named else None
    if head is not None:
        text = text[head.end():]  # the words of the user: what the menu wrote before them is not theirs
    clean = plain(text)
    answers_only = facts.posture == RESPOND
    reading = answers_only or _QUESTION.search(clean) is not None
    processing_review = not reading and (facts.posture == PROPOSE or _PROCESSING_REVIEW.search(clean) is not None)
    spoken: List[Tuple[float, Rule]] = [(-1, rule) for rule in asked]
    for rule in RULES:
        if rule.key in NAMED:
            continue
        position = -1 if rule in asked or rule.key == "panel_layout" else _hit(rule, clean, text, facts.section)
        if rule.key == "panel_review" and rule not in asked:
            position = _review_place(clean, position, bool(named))
        elif rule.key == "panel_layout" and rule not in asked:
            position = _layout_place(clean, any(other.key == "panel_review" for _place, other in spoken))
        if position > -1:  # the review may speak before everything
            spoken.append((position, rule))
    spoken = _studio_placed(clean, spoken, asked)
    # A conversation to keep as a skill is about what was done: what its sentence names from there on (« la méthode des
    # panneaux ») asks for nothing more; what the request asks before, or in another sentence, keeps its tools. Asked by
    # the menu (``rules``), in any language: that tool alone.
    if "skill_save" in rules:
        spoken = [(place, rule) for place, rule in spoken if rule.key == "skill_save"]
    elif any(rule.key == "skill_save" for _place, rule in spoken):
        about = _skill_asked(clean)
        spoken = [(place, rule) for place, rule in spoken
                  if (about is not None if rule.key == "skill_save"
                      else about is None or not about[0] <= place < about[1])]
    if (not reading and any(rule.key == "panel_review" for _place, rule in spoken)
            and _REVIEW_QUESTION.search(clean) is not None and "?" not in clean.rstrip(" \t\n?!.…")):
        reading = True  # a review asked as a question, and nothing after it
    elsewhere = not spoken  # said in neither French nor English: German, Spanish, Italian, Portuguese
    if elsewhere:
        spoken = _elsewhere(clean)
        reading = reading or _QUESTION_ELSEWHERE.search(clean) is not None
    if any(rule.key not in ALONE and rule.key not in SPARE for _place, rule in spoken):
        spoken = [(place, rule) for place, rule in spoken if rule.key not in ALONE]  # a trade: only when it is alone
    if any(rule.key in ALONE - LATER for _place, rule in spoken):
        spoken = [(place, rule) for place, rule in spoken if rule.key not in LATER]
    spoken += [(len(clean) + 1, rule) for rule in named]  # after what the words ask for
    pair: Tuple[str, ...] = ()
    if two and not asked and not named and skills and not answers_only:
        pair = _two_parts(text, facts, held, skills, loaded, any(rule.key == "panel_studio" for _place, rule in spoken))
    if not spoken and not pair:
        return Offer()
    spoken.sort(key=lambda item: item[0])
    mapped_review = (processing_review and PROPOSE_PROCESSING_MAP in held and facts.layers > 0
                     and any(rule.key == "processing_map_review" for _, rule in spoken)
                     and not any(rule.key == "processing_chain_review" for _, rule in spoken))
    if mapped_review:
        spoken.sort(key=lambda item: item[1].key != "processing_map_review")
    tools: List[str] = []
    why: List[str] = []
    weight = 0

    def wanted(name: str) -> bool:
        spec = held.get(name)
        if spec is None or name in tools:
            return False
        return not (reading and not getattr(spec, "read_only", False))

    for _position, rule in spoken:
        if rule.needs == "point_cloud" and not _met(rule.needs, facts):
            continue
        if rule.key == "processing_map_review" and not mapped_review:
            continue
        if mapped_review and rule.key in ("layout_make", "print_ready"):
            continue
        candidates = ("propose_processing", "describe_algorithm") if rule.key == "processing" and processing_review else rule.tools
        if processing_review and rule.key in _BY_EXAMPLE:  # as for ``processing``: shown before it is run
            candidates = tuple("propose_processing" if name == "run_algorithm" else name for name in candidates)
        if rule.key == "data_of_place" and not facts.prefers_osm:
            candidates = ("add_service_layer", "search_datasets")
        elif rule.key == "network_analysis" and re.search(_LAYOUT, clean):
            candidates = ("propose_processing", "processing_catalogue", "describe_layer")
        elif rule.key == "processing_chain_review" and re.search(_LAYOUT, clean):
            candidates = ("propose_processing", "describe_algorithm")
        names = [name for name in candidates if wanted(name)]
        if not names:
            continue
        if rule.key in NAMED:  # as many as the request has room for, in their order
            kept = []
            for name in names:
                cost = weigh(held[name]) if weigh is not None else 0
                if len(tools) + len(kept) < MAX_TOOLS and (weigh is None or weight + cost <= MAX_CHARS):
                    kept.append(name)
                    weight += cost
            tools.extend(kept)
            if kept:
                why.append(rule.key)
            continue
        cost = sum(weigh(held[name]) for name in names) if weigh is not None else 0
        if len(tools) + len(names) > MAX_TOOLS or (weigh is not None and weight + cost > MAX_CHARS):
            continue
        tools.extend(names)
        weight += cost
        why.append(rule.key)
    joined: List[str] = []
    asking = _asks(clean, elsewhere)
    if skills and not answers_only:
        for _position, rule in sorted(spoken, key=lambda item: 0 if item[1].key == _WHOLE else 2 if item[1].key in SPARE else 1):
            if rule.key == "processing_map_review" and not mapped_review:
                continue
            skill = rule.skill
            # The user prefers an official source, or the request names one, or what one alone holds (« Ajoute les
            # parcelles cadastrales de Toulouse », « Add the elevation of Grenoble »): its services and their filters, not
            # the tags of OpenStreetMap
            if rule.key == "data_of_place" and (not facts.prefers_osm or re.search(_OFFICIAL, clean) or any(
                    other.key in _OFFICIAL_RULES for _place, other in spoken)):
                skill = "open-data"
            if asking and skill not in ADVISING and rule not in asked:
                continue
            if (not skill or skill in loaded or skill not in skills or not _met(rule.needs, facts)):
                continue
            joined.append(skill)
            why.append("skill:" + skill)
            break
        # Two things of two natures asked one after the other: both skills, the first never traded for another
        if pair and (not asking or set(pair) <= ADVISING) and sum(map(_joined_weight, pair)) <= MAX_JOINED:
            kept = joined[0] if joined else ""
            if kept in _PANEL_SKILLS and pair[1] in _PANEL_SKILLS:
                pair = (pair[0], kept)  # the skill of the panels stays the one the words joined
            if not kept or kept in pair:
                why = [reason for reason in why if not reason.startswith("skill:")]
                joined = list(pair)
                if pair[1] in _PANEL_SKILLS:  # « puis un panneau » says no verb: its tools are offered all the same
                    for name in ("create_module", "create_widget"):
                        cost = weigh(held[name]) if weigh is not None and wanted(name) else 0
                        if wanted(name) and len(tools) < MAX_TOOLS and (weigh is None or weight + cost <= MAX_CHARS):
                            tools.append(name)
                            weight += cost
                why.extend("skill:" + name for name in joined)
    return Offer(tuple(tools), tuple(joined), tuple(why))
