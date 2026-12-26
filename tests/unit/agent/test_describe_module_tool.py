# -*- coding: utf-8 -*-
"""describe_module in the catalog of the chat, and the review of a panel it serves (26/12/2026).

A light tool that only reads: it runs in the four modes, comes with the skill panel-review, is listed in the index
meanwhile, and no recipe keeps it. A request that asks what is wrong with a panel there is offers it and joins the
skill; one that designs, or that only looks like one, does not.
"""
import importlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from core.agent.families import CORE, bringing
from core.agent.json_schema import validate
from core.agent.permissions import RUN, PermissionPolicy
from core.agent.postures import POSTURES, posture_level
from core.agent.preoffer import ADVISING, Facts, RESPOND, decide
from core.agent.recipes import NOT_KEPT
from core.agent.request_kind import PANEL, _BY_KIND
from core.agent.session import tool_weight
from core.agent.skills import SKILLS
from core.agent.tool_catalog import DESCRIBE_MODULE, PROPOSE_PANELS, chat_tools, family_of
from core.agent.tool_schema import for_model

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TOOLS = {tool.name: tool for tool in chat_tools()}
VECTOR = Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset(), posture="act")
HELD = {name: tool for name, tool in TOOLS.items() if name not in CORE}
SIZES = {name: len(skill.body) for name, skill in SKILLS.items() if skill.trust == "builtin"}
CHANGES = {"set_widget", "set_module", "remove_widget", "remove_module", "create_widget", "create_module",
           "split_module"}


def offer(text, facts=VECTOR):
    return decide(text, facts, HELD, skills=SIZES, weigh=tool_weight)


def test_it_only_reads_belongs_to_the_chat_and_weighs_little():
    tool = TOOLS[DESCRIBE_MODULE]
    assert tool.read_only and tool.chat_only and not tool.requires_confirmation
    assert tool.summary and family_of(DESCRIBE_MODULE) == family_of(PROPOSE_PANELS)
    weight = len(json.dumps({"name": tool.name, "description": tool.description,
                             "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))
    assert weight < 450, weight  # 376 on 26/12/2026
    assert tool.input_schema["required"] == ["module_id"] and set(tool.input_schema["properties"]) == {"module_id"}


@pytest.mark.parametrize("arguments, valid", [
    ({"module_id": "m1"}, True), ({"module_id": "Sites"}, True), ({}, False), ({"module_id": ""}, False),
    ({"module_id": "x" * 24}, True),  # a title, as the request names it, has up to 24 characters
    ({"module_id": "x" * 25}, False), ({"module_id": "m1", "fix": True}, False),
])
def test_its_arguments(arguments, valid):
    assert (validate(arguments, TOOLS[DESCRIBE_MODULE].input_schema) == []) is valid


@pytest.mark.parametrize("posture", POSTURES)
def test_it_runs_in_every_mode(posture):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    assert policy.verdict(TOOLS[DESCRIBE_MODULE], {"module_id": "m1"}) == RUN


def test_it_comes_with_the_skill_that_reviews_a_panel_and_no_recipe_keeps_it():
    assert DESCRIBE_MODULE not in CORE and DESCRIBE_MODULE in NOT_KEPT and DESCRIBE_MODULE in _BY_KIND[PANEL]
    assert bringing(list(TOOLS.values()), SKILLS.values())[DESCRIBE_MODULE] == ["panel-review"]
    skill = SKILLS["panel-review"]
    assert skill.trust == "builtin" and "panel-review" in ADVISING
    assert set(skill.tools) == {"describe_module", "describe_layer", "set_widget", "set_module", "remove_widget",
                                "create_widget", "split_module", "ask_user"}
    assert all(name in TOOLS for name in skill.tools)
    assert skill.requires == ("describe_module",)  # without the tool the skill would tell to call what is not there


def test_the_skill_reads_first_says_little_and_changes_one_thing_at_a_time():
    body = SKILLS["panel-review"].body
    for words in ("describe_module on that panel, once", "three findings at most", "ask_user", "One change at a time",
                  "split_module without parts", "remove_widget only for a widget the user said they do not use",
                  "Never remove a widget and make it again", "Propose nothing"):
        assert words in body, words
    assert len(body) < 4400, len(body)


def test_the_skill_asks_for_nothing_the_other_skills_or_the_panels_gainsay():
    """Review of 26/12/2026. skills/modules puts the count first, skills/panel-design what chooses: an order is no
    finding. The band of a panel counts. A widget moved is drawn again, and a spatial filter moved changes what the
    panel filters (row_look.STEPS_MOVED): « nothing else of it changes » was false."""
    body = SKILLS["panel-review"].body
    for words in ("Not findings: the order of the widgets", "a count that is\n  missing",
                  "a card of several widgets is one", "A widget to move, when the user asks",
                  "moving one changes what the panel filters next: say it before moving one",
                  "a value clicked there and not filtered yet is dropped"):
        assert words in body, words
    # ... and skills/panel-design keeps one widget for a field across the panels: the review says nothing of it;
    # a widget takes a title of 60 characters, a panel of 24
    for words in ("nothing else of it changes", "what chooses first, then the figures", "Two filters of one field",
                  "Nothing says how many features", "the same choice at the top of two panels", "24\n  characters"):
        assert words not in body, words


@pytest.mark.parametrize("text", [
    "Relis mon panneau Sites",
    "Peux-tu relire mon tableau de bord ?",
    "Critique le panneau Zones et dis-moi quoi changer",
    "Que penses-tu de mon panneau Sites ?",
    "Qu’est-ce qui ne va pas dans mon tableau de bord ?",
    "What's wrong with my dashboard?",
    "Review my panel Sites and tell me what to fix",
    "What do you think of the panel Zones?",
    "Fais-moi une revue du panneau Explore",
    "Mon tableau de bord, qu'en penses-tu ?",
    "Mon panneau Sites, critique-le",
    "What would you improve in my dashboard?",
    "Audite mon tableau de bord",
    "Passe en revue le panneau Sites",
    "Relis mon tableau de bord et améliore-le",  # reads first: before the conversation that designs
    # Named by its menu (« Ask the agent about … »): the words that judge are enough
    "Panneau « Sites » (m1) : qu'en penses-tu ?",
    "Panneau « Sites » (m1) : relis-le",
    "Panel “Sites” (m1): what's wrong?",
    "Widget « Usages » (m1.w3) : que penses-tu de ce widget ?",
    # Review of 26/12/2026: the name of the panel before the noun, « custom », the polite plural, all of them
    "Review my custom panel Sites", "Review a custom panel", "What's wrong with my custom panel?",
    "review my Sites panel", "What's wrong with my Sites panel?", "What do you think of my Sites dashboard?",
    "review all my panels", "review my Sites dashboard", "Relisez mon panneau Sites", "Relis-moi le panneau Sites",
    "Que pensez-vous de mon panneau Sites ?", "Votre avis sur mon panneau Sites", "Relis tous mes panneaux",
    "Qu'est-ce qui cloche dans mon panneau ?",
    "Panel “Sites” (m1): review", "Panneau « Sites » (m1) : critique", "Panel “Sites” (m1): any feedback?",
    "Widget “Usages” (m1.w3): what's wrong with it?", "Panel “Sites” (m1): what do you think?",
    # The review comes first in the request: read before the rest
    "Relis mon panneau Sites et colore les communes par population",
    "Passe en revue le panneau Sites et découpe-le en deux panneaux",
    # Follow-up of 26/12/2026. Said as one says it after the name its menu wrote: who is asked, the pronoun before
    # the verb, what is to come of it, the politeness
    "Panneau « Sites » (m1) : relis-le et dis-moi quoi changer", "Panneau « Sites » (m1) : critique-le sans rien changer",
    "Panneau « Sites » (m1) : donne-moi ton avis", "Panneau « Sites » (m1) : ton avis stp",
    "Panneau « Sites » (m1) : relis-le stp", "Panneau « Sites » (m1) : relis-le s'il te plaît",
    "Panneau « Sites » (m1) : dis-moi ce qui ne va pas", "Panneau « Sites » (m1) : dis-moi ce qui cloche",
    "Panneau « Sites » (m1) : peux-tu le relire ?", "Panel “Sites” (m1): review it and tell me what to fix",
    "Panel “Sites” (m1): review it, change nothing", "Panel “Sites” (m1): tell me what's wrong",
    "Panneau « Sites » (m1) : que changerais-tu en premier ?", "Panel “Sites” (m1): what is wrong here?",
    "Panel “Sites” (m1): what would you change here?", "Panneau « Sites » (m1) : tu en penses quoi ?",
    "Panneau « Sites » (m1) : fais-moi une critique", "Panel “Sites” (m1): any thoughts?",
    "Panel “Sites” (m1): give me feedback", "Widget « Usages » (m1.w3) : relis-le stp",
    # ... an id typed, of one widget or of several
    "Relis m1.w3 s'il te plaît", "Que penses-tu de m1.w3 ?", "Relis m1.w3 et m1.w4",
    # ... nothing is asked before it: what was done, what is finished, what is felt, where
    "Dans mon panneau Sites, dis-moi ce qui cloche", "Dans le panneau Sites, critique-le",
    "Le style des couches est fini. Relis mon panneau Sites",
    "J'ai coloré les communes, maintenant relis mon panneau Sites", "J'ai fait un panneau avec un widget, relis-le",
    "Trop de widgets : relis mon panneau Sites", "Le panneau est fait, relis-le",
    "Mon panneau Sites est terminé, tu en penses quoi ?",
    # ... the panel of the user, whatever it holds or is named, and a panel of the world named beside it
    "Critique mon panneau de chantiers", "Relis mon panneau Sites, il compte les panneaux d'information",
    "Relis le panneau Sites, il compte les panneaux d'information",
    "Relis mon panneau « Panneaux électoraux »", "Review my panel along with the map", "Review my panel of the roads",
    "What's wrong with my panel of the towns?", "Review the panels of the wind farm, then review my dashboard",
    # ... the common ways: a longer question, an opinion asked for, a name quoted, a word before the noun, an adverb
    "Qu'est-ce que tu penses de mon panneau Sites ?", "Donne-moi un avis sur mon panneau Sites",
    "review my “Sites” panel", "Relis mon nouveau panneau", "Relis mes deux panneaux", "Relis bien mon panneau Sites",
    "Relis l'autre panneau",
    # ... two words before « panel », and a name that starts as a word left out (« for », « or »)
    "Review my old Sites panel", "Review my Forest panel", "Review my Orders panel",
    # ... not at the start, and before a design: read first
    "Stp, relis mon tableau de bord et améliore-le",
])
def test_a_request_that_judges_a_panel_there_is_reads_it_with_the_skill(text):
    found = offer(text)
    assert found.tools[0] == DESCRIBE_MODULE and found.skills == ("panel-review",), found


@pytest.mark.parametrize("text", [
    "What's wrong with my dashboard?", "Panel “Sites” (m1): what's wrong?", "What do you think of the panel Zones?",
    # Review of 26/12/2026: the French questions were offered create_widget and remove_widget
    "Qu'est-ce qui cloche dans mon panneau ?", "Que penses-tu de ce panneau ?",
    "Qu’est-ce qui ne va pas dans mon tableau de bord ?", "Que pensez-vous de mon tableau de bord ?",
    "Que changerais-tu dans mon panneau Sites ?", "Qu'améliorerais-tu dans mon panneau Sites ?",
    "Ton avis sur mon panneau Sites ?",
    # Follow-up of 26/12/2026: the ways added to the review
    "Qu'est-ce que tu penses de mon panneau Sites ?", "Panneau « Sites » (m1) : tu en penses quoi ?",
    "Panel “Sites” (m1): any thoughts?", "Que penses-tu de m1.w3 ?", "Un avis sur mon panneau Sites ?",
])
def test_a_question_reads_and_is_offered_nothing_that_changes(text):
    found = offer(text)
    assert DESCRIBE_MODULE in found.tools and not CHANGES & set(found.tools), found


@pytest.mark.parametrize("text, tool", [
    ("Qu'est-ce qui est à moins de 500 m des écoles ? Sélectionne-les", "select_features"),
    ("Qu'est-ce qui est à moins de 500 m des écoles ? Mets-les en rouge", "set_layer_style"),
    ("Qu'est-ce qui cloche dans mon panneau ? Ajoute une liste des communes", "create_widget"),
])
def test_a_question_followed_by_an_order_keeps_the_tool_that_changes(text, tool):
    """Review of the correction (26/12/2026): the starts added to the questions were read of any request. They count
    only where the review of a panel speaks, and when the question is the whole request."""
    assert tool in offer(text).tools, offer(text)


def test_the_questions_of_the_other_requests_are_read_as_before():
    from core.agent import preoffer
    asked = "Qu'est-ce que je peux envoyer au client ? Filtre les communes de l'Ariège et exporte un zip"
    assert preoffer.wants_filtered_zip(asked)
    for text in ("Qu'est-ce que tu peux faire ?", "Que penses-tu d'ajouter les bâtiments OSM de Toulouse ? Vas-y"):
        assert preoffer._QUESTION.search(preoffer.plain(text)) is None


def test_in_the_mode_that_only_answers_it_reads_without_the_skill():
    found = offer("Relis mon panneau Sites", Facts(kinds=frozenset({"vector"}), layers=2, posture=RESPOND))
    assert found.tools == (DESCRIBE_MODULE,) and found.skills == (), found


@pytest.mark.parametrize("text, skill", [
    ("Améliore mon tableau de bord", "panel-studio"),  # a verb of design
    ("Revois mon panneau Sites avec moi", "panel-studio"),
    ("Crée un panneau Zones avec une liste des communes", "modules"),
    ("Ajoute les sites critiques dans le panneau Sites", "modules"),  # an adjective, not the verb
    ("Mets le niveau critique dans le panneau Sites", "modules"),
    ("Widget « Surface » (m1.w3) : évalue la moyenne plutôt que la somme", "modules"),
    ("Widget « Sites » (m1.w3) : montre seulement les sites critiques", "modules"),
    # Review of 26/12/2026: after the name its menu wrote, an order that holds a word that judges is still an order
    ("Widget « X » (m1.w3) : relis la table des parcelles et corrige les codes", "modules"),
    ("Widget « X » (m1.w3) : ce qui ne va pas c'est le titre, renomme-le Usages", "modules"),
    ("Widget « X » (m1.w3) : passe en revue les valeurs et enlève les doublons", "modules"),
    ("Panneau « Sites » (m1) : ajoute un camembert des types puis relis les titres", "modules"),
    ("Widget “Usages” (m1.w3): change its field to nature and review this", "editing"),
    # Follow-up of 26/12/2026: what may follow the judgment is what is to come of it, not another order
    ("Panneau « Sites » (m1) : relis-le et corrige les titres", "modules"),
    ("Panel “Sites” (m1): review it and add a slider", "modules"),
    ("Widget « X » (m1.w3) : fais-moi une critique des valeurs", "modules"),
    ("Panneau « Sites » (m1) : donne-moi la liste des widgets", "modules"),
    ("Dans le panneau Sites, ajoute un avis de travaux", "modules"),  # a notice, not an opinion
])
def test_a_request_that_designs_or_makes_is_not_a_review(text, skill):
    found = offer(text)
    assert DESCRIBE_MODULE not in found.tools and found.skills == (skill,), found


@pytest.mark.parametrize("text, skill", [
    ("Ajoute les bâtiments de Toulouse depuis OSM puis relis mon panneau Sites", "openstreetmap"),
    ("Crée une mise en page A3 et relis mon panneau Sites", "layouts"),
    ("Crée un panneau Zones avec une liste, puis relis-le", "modules"),
    ("Ajoute un widget à mon panneau Sites et relis-le", "modules"),
    ("Améliore mon tableau de bord puis relis-le", "panel-studio"),
    ("Panneau « Sites » (m1) : crée un panneau Zones à côté, ton avis m'intéresse", "modules"),
    # Follow-up of 26/12/2026: what stands before the review asks for something, whatever it starts with
    ("J'ai ajouté une couche, colore-la en rouge et relis mon panneau", "cartography"),
    ("J'ai besoin d'un curseur sur la population dans mon panneau Sites, puis relis-le", "modules"),
    ("Dans mon panneau Sites, ajoute un curseur puis dis-moi ce qui cloche", "modules"),
    ("I have to add a slider to my panel, then review it", "modules"),
    ("Colore les communes puis relis mon panneau Sites", "cartography"),
    ("Dans mon panneau Sites ajoute un curseur et dis-moi ce qui cloche", "modules"),  # more than where: an order
])
def test_a_review_asked_after_something_else_leaves_it_its_skill(text, skill):
    """Review of 26/12/2026: the rule spoke from the start of any request, and one skill is joined: the request that
    makes a panel lost the skill that makes it (« It makes no panel », says panel-review). The panel is still read."""
    found = offer(text, Facts(kinds=frozenset({"vector"}), layers=2, sources=frozenset({"overpass_fr"}), posture="act"))
    assert found.skills == (skill,) and DESCRIBE_MODULE in found.tools, found


@pytest.mark.parametrize("text, place", [
    ("Relis mon panneau Sites", 0),
    ("Ajoute les bâtiments depuis OSM puis relis mon panneau", 37),  # where it is asked
    ("Mon tableau de bord, qu'en penses-tu ?", 4),  # at the word of the panel it is said of
    ("Stp, relis mon tableau de bord et améliore-le", 0),  # a design after it speaks from the start: read first
    ("Dans mon panneau Sites, dis-moi ce qui cloche", -0.5),  # nothing asked before it: before everything
    ("Le style des couches est fini. Relis mon panneau Sites", -0.5),
    ("Trop de widgets : relis mon panneau Sites", -0.5),
    ("Évalue les panneaux d'information", -1),  # a panel of the world: it does not speak
    ("Review my processing panel", -1),
])
def test_where_the_review_speaks(text, place):
    """Follow-up of 26/12/2026: the review of the correction removed each of these places and no test fell."""
    from core.agent import preoffer
    clean = preoffer.plain(text)
    rule = next(rule for rule in preoffer.RULES if rule.key == "panel_review")
    assert preoffer._review_place(clean, preoffer._hit(rule, clean, text, ""), False) == place


def test_what_is_wrong_with_something_else_is_not_said_of_the_panel():
    found = offer("Mon panneau Sites compte les logements, ce qui ne va pas avec la couche communes c'est son style, "
                  "change la couleur")
    assert found.skills == ("cartography",) and DESCRIBE_MODULE not in found.tools, found


@pytest.mark.parametrize("text", [
    "Évalue la surface des panneaux solaires de la commune", "Review the layer panel",
    "Évalue le nombre de panneaux nécessaires", "Que penses-tu de créer un panneau pour les sites ?",
    "Relis la table des parcelles et corrige les codes", "What's wrong with the layer roads?",
    # Review of 26/12/2026: the panels of the world, and a word that judges without the panel for its object
    "Évalue les panneaux électoraux de la commune", "Évalue les panneaux d'information",
    "Passe en revue les panneaux d'entrée de ville", "Review the panels of the wind farm",
    "Inspect and assess panels along the road", "Sélectionne les routes avec un état critique panneau par panneau",
    "Évalue la surface des panneaux", "Review the attribute table and the panel",
    "Widget “X” (m1.w3): what's wrong with this layer?",
    # Review of the correction: a word before « panel » is the name of a custom panel only after a possessive
    "Evaluate the photovoltaic panels of the commune", "Assess the wind farm panels", "Review the exploring panel",
    "Review the FILTERING panel", "What do you think of the agent panel?", "Review the attribute form panel",
    "Review the solar farm panels", "Assess the electrical panels of each building",
    "Review these traffic panels and count them", "Evaluate the average panel area",
    # Follow-up of 26/12/2026: read of the panel that is judged. A panel of QGIS under a possessive, one named after
    # the judgment, the panels of the world with a word before the noun, three words before « panel »
    "Review my processing panel", "Review my layers panel", "The layers panel: what do you think?",
    "My browser panel: what's wrong?", "Évalue les deux panneaux d'entrée de ville",
    "Les panneaux lumineux de la ville : qu'en penses-tu ?", "Passe en revue les panneaux de chantier",
    "Review my big blue Sites panel",
])
def test_what_only_looks_like_a_review_of_a_panel_reads_none(text):
    found = offer(text)
    assert DESCRIBE_MODULE not in found.tools and "panel-review" not in found.skills, found


@pytest.mark.parametrize("text, skill", [
    ("Evaluate the photovoltaic panels of the commune", "renewable-energy"), ("Review the exploring panel", "panels"),
    ("Review the attribute form panel", "forms"),
])
def test_a_panel_that_is_none_of_the_user_keeps_the_skill_it_had(text, skill):
    assert offer(text).skills == (skill,), offer(text)


def test_an_article_alone_is_enough_before_the_panel():
    assert offer("Review the panels").skills == ("panel-review",)


# --- on the bench of the eval cases: the real models of the panels, no Qt ------------------------------------------

@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("panel_review_bench", ROOT / "scripts" / "agent_eval.py")
    module = importlib.util.module_from_spec(spec)
    original = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original
    return module


@pytest.mark.parametrize("families", [False, True])
def test_the_cases_of_the_skill_run_without_tool_errors_and_check_the_result(bench, families):
    cases = [case for case in bench.load_cases() if case.get("skill") == "panel-review"]
    assert len(cases) == 3 and all("modules" in case.get("project_after", {}) for case in cases)
    for case in cases:
        provider = bench.AnthropicProvider(bench.ProviderConfig("scripted"))
        result = bench.run_case(case, provider, bench.ScriptedTransport(bench.expected_script(case)), families=families)
        assert result["passed"] and not result["tool_errors"], (case["id"], result)


def test_the_bench_reads_a_panel_as_the_tool_does(bench):
    case = next(case for case in bench.load_cases() if case["id"] == "panel_review_reads_before_it_says")
    project = bench.SimulatedProject(case["setup"])
    answer = project.handlers()["describe_module"]({"module_id": "Sites"})
    assert [(row["id"], row.get("field", "")) for row in answer["module"]["rows"]] == [
        ("m1.w1", "dept"), ("m1.w2", "dept"), ("m1.w3", "population"), ("m1.w4", "")]
    review = importlib.import_module("core.modules.panel_review")
    assert answer["remarks"] == [review.SAME_NAME.format(ids="m1.w1, m1.w2", name="Department"),
                                 review.NO_TITLE.format(ids="m1.w3", fields="population")]
    with pytest.raises(bench.ToolFailure, match="No unambiguous custom panel"):
        project.handlers()["describe_module"]({"module_id": "Zones"})
    assert [row["id"] for row in project.custom_panels.modules[0]["rows"]] == ["m1.w1", "m1.w2", "m1.w3", "m1.w4"]
