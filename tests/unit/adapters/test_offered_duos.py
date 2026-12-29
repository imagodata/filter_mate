# -*- coding: utf-8 -*-
"""The dashboards the agent proposes are the duos « + » offers (2026-12-18).

Asked by Simon: « + » and the agent offer the same list; the agent asks which dashboard before it builds one; what it
makes has its upper panel. propose_panels changes nothing: the model reads each offer in a few words. Create goes
through the checks of the tools of the custom panels (ModuleTools) and makes the duos of ``ready_duos.panels``, all
or none, in the form chosen on the card: a duo, a panel above and one below, a single panel. The real tools, loaded
as in test_layout_edit_guards; the store of the tabs and the making of a row (which reads the layers of QGIS:
tests/qgis_headless/check_ready_duos.py) are stand-ins.
"""
import importlib
from unittest.mock import MagicMock

import pytest

from .test_layout_edit_guards import _PKG, TAB, ToolFailure, dock, model, modules_tools  # noqa: F401 - dock: fixture

pytestmark = pytest.mark.unit

ready_duos = importlib.import_module(_PKG + ".core.modules.ready_duos")
adapter = importlib.import_module(_PKG + ".adapters.modules.ready_duos")
kinds = importlib.import_module(_PKG + ".core.modules.kinds")
icons = importlib.import_module(_PKG + ".core.modules.icons")
WidgetError = importlib.import_module(_PKG + ".core.modules.errors").WidgetError
Link = importlib.import_module(_PKG + ".core.modules.facets").Link


def duo(title, layer="places"):
    return ready_duos.Duo((title,), (dict(kind="pick", layer=layer, field="name", title="Places"),),
                          (dict(kind="values", layer=layer, field="type", title="type"),
                           dict(kind="stat", layer=layer, aggregate="count", title="Places")))


@pytest.fixture
def offers():
    guessed = ready_duos.Offer(ready_duos.GUESSED, ("Stops",), (ready_duos.WHY_GUESSED, "district"),
                               (duo("Stops by district", "stops"),), (Link("districts", "name", "stops", "district"),),
                               (duo("Stops", "stops"),))
    return [ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "district_id"),
                             (duo("Places"), duo("Visits", "visits"))), guessed]


@pytest.fixture
def made(monkeypatch):
    """``ready_duos.panels`` as it is, a row made without QGIS: a figure that bears the title asked for."""
    def row(modules, module_id, kind, layer="", title="", project=None, **_args):
        if layer == "gone":
            raise WidgetError("Its layer is gone.")
        tab = next(item for item in modules if item["id"] == module_id)
        base = dict(id=f"{module_id}.w{len(tab['rows']) + 1}", kind="stat", layer_id=layer, layer_name=layer,
                    title=str(title), field="", show_title=True)
        return kinds.get("stat").make(base, aggregate="count")
    monkeypatch.setattr(adapter, "create_row", row)
    monkeypatch.setattr(adapter, "QgsProject", MagicMock())


def tools(dock):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock())


def test_the_model_reads_each_dashboard_in_a_few_words(offers):
    """What stands above and below each pair in plain words, for the model to tell the user (18/12/2026: « Choice » and
    « type, figures » told it nothing of what the panels do)."""
    answer = modules_tools.offers_answer(offers)
    assert [offer["title"] for offer in answer["proposed"]] == ["Places", "Stops"]
    plainly = {"above": "a list of Places to choose one",
               "below": "the values of type to tick; how many features of Places are left"}
    assert answer["proposed"][0] == {"title": "Places", "reason": "Key district_id", "duos": [
        dict(title="Places", **plainly), dict(title="Visits", **plainly)]}
    # A link guessed, or said by a form or a join, is confirmed in « + »: the card makes the duos without it, and the
    # model is told
    assert answer["proposed"][1]["duos"] == [dict(title="Stops", **plainly)]
    assert "+ button" in answer["proposed"][1]["unconfirmed_link"] and "guess" not in str(answer["proposed"])
    assert "which one" in answer["note"] and "Do not repeat" in answer["note"]
    assert all(word in answer["note"] for word in ("a duo", "above and one below", "single panel"))
    assert len(str(answer)) < 1200  # three pairs said in plain words


def test_no_dashboard_to_offer_is_said_with_what_to_do_next():
    answer = modules_tools.offers_answer([])
    assert answer["proposed"] == [] and "create_module" in answer["reason"] and "note" not in answer
    assert "Do not build again" in answer["reason"]  # none left to offer is also: the project has them already


def test_create_makes_an_upper_and_a_lower_panel_for_each_duo(dock, offers, made):  # noqa: F811
    panels, uppers = tools(dock).create_offered(offers, ("places", "visits", "stops"))
    assert [(panel["title"], panel["place"]) for panel in panels] == [
        ("Places", "bottom"), ("Places", "top"), ("Visits", "bottom"), ("Visits", "top"),
        ("Stops", "bottom"), ("Stops", "top")]
    assert uppers == [panel["id"] for panel in panels if panel["place"] == "top"]
    assert model.duos(dock.saved["modules"]) == {upper: lower["id"] for upper, lower in zip(uppers, panels[::2])}
    assert not any(panel.get("auto") for panel in panels), "a choice selects, Filter filters"
    dock._fm_modules.save.assert_called_once()
    assert dock.saved["modules"][0] == TAB  # the panel that was there
    assert [[row["title"] for row in panel["rows"]] for panel in panels[:2]] == [["type", "Places"], ["Places"]]


def test_a_panel_above_and_one_below_are_the_same_two_without_the_duo(dock, offers, made):  # noqa: F811
    """2026-12-18: « je veux qu'on puisse avoir des panneaux en haut et en bas ou duo ou simple »."""
    panels, uppers = tools(dock).create_offered(offers[:1], ("places", "visits"), form=ready_duos.APART)
    assert [(panel["title"], panel["place"]) for panel in panels] == [
        ("Places", "bottom"), ("Places", "top"), ("Visits", "bottom"), ("Visits", "top")]
    assert uppers == [panels[1]["id"], panels[3]["id"]] and model.duos(dock.saved["modules"]) == {}


def test_the_panels_around_one_layer_have_each_their_icon_on_the_tabs(dock, made):  # noqa: F811
    """Three pins for « Lieux », « Note » and « Visites » (audit of 23/12/2026, B1). A pair is one tab, with the icon
    of its panel above: the one below keeps the icon of the subject, which hides none."""
    pin, columns = icons.WORDS["pin"], icons.WORDS["chart_columns"]
    around = ready_duos.Offer(ready_duos.KEYS, ("Lieux",), (ready_duos.WHY_KEY, "id"),
                              (duo("Lieux", "lieux"), duo("Visites", "lieux")))
    found = {}
    for form in (ready_duos.DUO, ready_duos.APART, ready_duos.SINGLE):
        dock.saved["modules"] = [dict(TAB)]
        panels, _firsts = tools(dock).create_offered([around], ("lieux",), form=form)
        found[form] = [(panel["title"], panel["place"], panel["icon"]) for panel in panels]
    assert found[ready_duos.DUO] == [("Lieux", "bottom", pin), ("Lieux", "top", pin),
                                     ("Visites", "bottom", pin), ("Visites", "top", columns)]
    assert found[ready_duos.APART][:2] == [("Lieux", "bottom", pin), ("Lieux", "top", columns)]  # two tabs
    assert found[ready_duos.SINGLE] == [("Lieux", "bottom", pin), ("Visites", "bottom", columns)]


def test_a_single_panel_holds_the_widgets_of_both_what_is_chosen_first(dock, offers, made):  # noqa: F811
    panels, firsts = tools(dock).create_offered(offers, ("places", "visits", "stops"), form=ready_duos.SINGLE)
    assert [(panel["title"], panel["place"]) for panel in panels] == [
        ("Places", "bottom"), ("Visits", "bottom"), ("Stops", "bottom")]
    assert firsts == [panel["id"] for panel in panels] and model.duos(dock.saved["modules"]) == {}
    assert [row["title"] for row in panels[0]["rows"]] == ["Places", "type", "Places"]


def test_a_single_panel_holds_no_more_than_a_panel_does(dock, made):  # noqa: F811
    many = tuple(dict(kind="stat", layer="places", aggregate="count", title=f"n{number}") for number in range(9))
    long = ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "id"),
                            (ready_duos.Duo(("Places",), many, many),))
    panels, _firsts = tools(dock).create_offered([long], ("places",), form=ready_duos.SINGLE)
    assert [len(panel["rows"]) for panel in panels] == [model.MAX_ROWS]
    dock.saved["modules"] = [dict(TAB)]  # else these figures are there already
    assert [len(panel["rows"]) for panel in tools(dock).create_offered([long], ("places",))[0]] == [9, 9]


def test_half_a_pair_is_none_whatever_the_form(dock, made):  # noqa: F811
    lame = ready_duos.Duo(("Trees",), (dict(kind="pick", layer="gone", field="name", title="Trees"),),
                          (dict(kind="stat", layer="places", aggregate="count", title="Places"),))
    offer = ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "id"), (lame, duo("Places")))
    for form in (ready_duos.DUO, ready_duos.APART):
        panels, _firsts = tools(dock).create_offered([offer], ("places", "gone"), form=form)
        assert [panel["title"] for panel in panels] == ["Places", "Places"], form
    single, _firsts = tools(dock).create_offered([offer], ("places", "gone"), form=ready_duos.SINGLE)
    assert [(panel["title"], len(panel["rows"])) for panel in single] == [("Places", 3)]  # no « Trees » of a count


def test_the_layers_around_a_choice_without_their_spatial_filter_are_none(dock, made):  # noqa: F811
    """Reviewed on 18/12/2026: its spatial filter refused, a duo « … and the layers around » counted them whole."""
    around = ready_duos.Duo(("Shops",), (dict(kind="pick", layer="shops", field="name", title="Shops"),),
                            (dict(kind="spatial", layer="gone", title="Around"),
                             dict(kind="stat", layer="places", aggregate="count", title="Places")))
    offer = ready_duos.Offer(ready_duos.AROUND, ("Shops",), (ready_duos.WHY_AROUND,), (around, duo("Places")))
    for form in ready_duos.FORMS:
        dock.saved["modules"] = [dict(TAB)]
        panels, _firsts = tools(dock).create_offered([offer], ("shops", "places", "gone"), form=form)
        assert {panel["title"] for panel in panels} == {"Places"}, form


def figures(title, layer="places"):
    """A duo of figures: what the stand-in rows of ``made`` are, so that the project is seen to show it."""
    count = dict(kind="stat", layer=layer, aggregate="count", title=title)
    return ready_duos.Duo((title,), (count,), (count,))


def test_what_was_made_since_is_not_made_again(dock, made):  # noqa: F811
    """Reviewed on 2026-12-18: two cards in the thread, or « + » then a card, and Create on the second one made the
    same panels twice. A duo two offers share is made once."""
    one = ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "id"), (figures("Places"),))
    both = ready_duos.Offer(ready_duos.KEYS, ("All",), (ready_duos.WHY_KEY, "id"),
                            (figures("Places"), figures("Visits", "visits")))
    panels, _firsts = tools(dock).create_offered([one, both], ("places", "visits"))
    assert [panel["title"] for panel in panels] == ["Places", "Places", "Visits", "Visits"]
    with pytest.raises(ToolFailure, match="has these panels already"):
        tools(dock).create_offered([both], ("places", "visits"), form=ready_duos.SINGLE)
    assert len(dock.saved["modules"]) == 5
    more = ready_duos.Offer(ready_duos.KEYS, ("More",), (ready_duos.WHY_KEY, "id"),
                            (figures("Places"), figures("Stops", "stops")))
    panels, _firsts = tools(dock).create_offered([more], ("places", "stops"))  # what is not there yet
    assert [panel["title"] for panel in panels] == ["Stops", "Stops"]


@pytest.mark.parametrize("form", [None, "", "DUO", "bogus"])
def test_a_form_that_is_none_of_the_three_makes_duos(dock, offers, made, form):  # noqa: F811
    panels, uppers = tools(dock).create_offered(offers[:1], ("places", "visits"), form=form)
    assert model.duos(dock.saved["modules"]) == {upper: lower["id"] for upper, lower in zip(uppers, panels[::2])}
    assert len(uppers) == 2


def test_made_apart_a_link_left_by_a_panel_gone_makes_no_duo(dock, offers, made):  # noqa: F811
    """A lower panel whose upper one went keeps its link: the panel made above with the same id is not its duo."""
    dock.saved["modules"] = [dict(TAB, id="m1", place="bottom", duo="m3")]
    panels, uppers = tools(dock).create_offered(offers[:1], ("places", "visits"), form=ready_duos.APART)
    assert "m3" in [panel["id"] for panel in panels] and model.duos(dock.saved["modules"]) == {}
    assert all("duo" not in panel for panel in dock.saved["modules"])


def test_an_offer_on_a_layer_gone_is_refused(dock, offers, made):  # noqa: F811
    with pytest.raises(ToolFailure, match="changed since"):
        tools(dock).create_offered(offers, ("places", "stops"))
    dock._fm_modules.save.assert_not_called()


def test_a_layer_counted_beside_another_is_one_of_those_an_offer_reads(dock, made):  # noqa: F811
    """The visits of a place, the places per district, the layers a spatial filter reaches: one of them gone, the
    offer is no longer the one the card shows."""
    widgets = (dict(kind="record", layer="places", title="Card", related=dict(layer="visits", fields=["day"])),
               dict(kind="stat", layer="places", aggregate="per", per="districts", title="Per district"),
               dict(kind="spatial", layer="places", targets=["trees"], title="Around"))
    offer = ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "id"),
                             (ready_duos.Duo(("Places",), widgets[:1], widgets[1:]),))
    assert modules_tools.offer_layers(offer) == {"places", "visits", "districts", "trees"}
    with pytest.raises(ToolFailure, match="changed since"):
        tools(dock).create_offered([offer], ("places", "visits", "districts"))


def test_the_ceiling_counts_two_panels_for_a_duo(dock, offers, made):  # noqa: F811
    dock.saved["modules"] = [dict(TAB, id=f"m{n}") for n in range(1, model.MAX_MODULES - 2)]
    with pytest.raises(ToolFailure, match="at most"):
        tools(dock).create_offered(offers[:1], ("places", "visits"))  # two duos: four panels, three places left
    dock._fm_modules.save.assert_not_called()
    assert len(tools(dock).create_offered(offers[:1], ("places", "visits"), form=ready_duos.SINGLE)[0]) == 2
    dock.saved["modules"] = [dict(TAB, id=f"m{n}") for n in range(1, model.MAX_MODULES - 2)]
    assert len(tools(dock).create_offered(offers[1:], ("stops",))[0]) == 2


def test_create_is_refused_while_the_layout_is_edited(dock, offers, made):  # noqa: F811
    dock._fm_layout_editor.editing = True
    with pytest.raises(ToolFailure, match="rearranging the panels"):
        tools(dock).create_offered(offers, ("places", "visits", "stops"))
    dock._fm_modules.save.assert_not_called()


def test_panels_that_cannot_be_made_are_said_and_nothing_is_saved(dock, offers, monkeypatch):  # noqa: F811
    def none(modules, duos, words=str, project=None, form=ready_duos.DUO):
        raise model.ModuleError("None of these panels could be made from the layers as they are.")
    monkeypatch.setattr(adapter, "panels", none)
    with pytest.raises(ToolFailure, match="None of these panels"):
        tools(dock).create_offered(offers, ("places", "visits", "stops"))
    dock._fm_modules.save.assert_not_called()


# --- « Above FILTERING », the form of « + » (20/12/2026): what FILTERING is set to ------------------------------------

def around(layer="places", targets=("roads", "shops")):
    return ready_duos.Duo(("Around",), (dict(kind="pick", layer=layer, field="name", title="Places"),),
                          (dict(kind="spatial", layer=layer, targets=list(targets), title="Around",
                                settings=dict(geometric_predicates=["Intersect"], buffer_value=150.0)),))


def test_filtering_is_set_for_the_panels_made_above_it_and_the_layers_the_project_has(made):
    """Review of 20/12/2026: the options of FILTERING were written for a duo whose panel could not be made, and one
    layer to filter gone since the offer refused them all."""
    project = MagicMock()
    project.mapLayer = lambda layer_id: None if layer_id == "shops" else object()
    duos = [around(), around("gone"), duo("Visits", "visits"), around("lone", targets=("shops",))]
    modules, uppers = adapter.panels([], duos, project=project, form=ready_duos.ABOVE)
    assert len(uppers) == 3 and model.explorers(modules) == [uppers[0], uppers[2]]
    assert model.duos(modules) == {uppers[1]: next(m["id"] for m in modules if m["place"] == "bottom")}, \
        "what FILTERING cannot stand for is made a duo"
    assert adapter.native_settings(duos, modules, project) == [
        dict(layer="places", filtering=dict(layers_to_filter=["roads"], geometric_predicates=["Intersect"],
                                            buffer_value=150.0))]
    assert adapter.native_settings(duos, [], project) == [], "no panel made: nothing is set"
    # Decided on 20/12/2026: an offer around a layer ticks no layer for the user. The relation and the distance are
    # set, and the layers to filter of FILTERING stay as the user has them.
    none = [around(targets=())]
    above = adapter.panels([], none, project=project, form=ready_duos.ABOVE)[0]
    assert adapter.native_settings(none, above, project) == [
        dict(layer="places", filtering=dict(geometric_predicates=["Intersect"], buffer_value=150.0))]
    apart = adapter.panels([], duos[:1], project=project, form=ready_duos.DUO)[0]
    assert adapter.native_settings(duos, apart, project) == [], "made a duo: its lower panel filters, not FILTERING"


def test_the_panels_of_a_duo_take_no_id_of_a_panel_gone(made, monkeypatch):
    monkeypatch.setattr(adapter, "retired", lambda: frozenset({"m1", "m3"}))
    modules, _uppers = adapter.panels([], [duo("Places")], project=MagicMock())
    assert sorted(module["id"] for module in modules) == ["m2", "m4"]


def test_the_dashboard_form_makes_the_single_panels_for_the_page_and_for_the_card(dock, made):  # noqa: F811
    """A8 of 23/12/2026: « Dashboard » is made as « Single panel » (the page then moves the panels to the window).
    Since 26/12/2026 the card of the agent makes them so too, and puts them in the window itself
    (ui/controllers/agent_panels.py); « Above FILTERING » is still made a duo there."""
    offer = ready_duos.Offer(ready_duos.KEYS, ("Places",), (ready_duos.WHY_KEY, "id"), (duo("Places"),))
    single, firsts = adapter.panels([], [duo("Places")], form=ready_duos.SINGLE, project=MagicMock())
    board, uppers = adapter.panels([], [duo("Places")], form=ready_duos.DASHBOARD, project=MagicMock())
    assert [(m["place"], len(m["rows"])) for m in board] == [(m["place"], len(m["rows"])) for m in single]
    assert len(board) == 1 and len(uppers) == len(firsts) == 1
    panels, firsts = tools(dock).create_offered([offer], ("places",), form=ready_duos.DASHBOARD)
    assert [(m["place"], len(m["rows"])) for m in panels] == [(m["place"], len(m["rows"])) for m in single]
    assert firsts == [panels[0]["id"]] and not model.duos(panels), "one panel for the pair, in no duo"


def test_the_model_is_told_of_the_fourth_form_only_where_the_card_has_it(offers):
    plain = modules_tools.offers_answer(offers)["note"]
    board = modules_tools.offers_answer(offers, dashboard=True)["note"]
    assert "Dashboard" not in plain and board.startswith(plain) and "Dashboard page of the panels window" in board
    assert "note" not in modules_tools.offers_answer([], dashboard=True)  # nothing offered: no card, no form
