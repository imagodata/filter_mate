# -*- coding: utf-8 -*-
"""The rules of a panel made from the menu of « + » (docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-
design.md): the field of its list, the panel a layer already explores in, a title of its own."""
import pytest

from core.modules import creation, model

pytestmark = pytest.mark.unit


def test_the_field_exploring_shows_is_the_field_of_the_list():
    exploring = {"single_selection_expression": '"nom"'}
    assert creation.shown_field(exploring, ["id", "nom"], "type", ["nom", "type"], "id") == "nom"
    assert creation.shown_field({"single_selection_expression": "nom"}, ["id", "nom"], "type", [], "id") == "nom"
    # An expression is not a field: the label of the layer
    exploring = {"single_selection_expression": "\"nom\" || ' ' || \"id\""}
    assert creation.shown_field(exploring, ["id", "nom", "type"], "type", ["nom", "type"], "id") == "type"


def test_without_a_label_the_first_text_then_the_key():
    assert creation.shown_field({}, ["id", "a"], "", ["a"], "id") == "a"
    assert creation.shown_field({}, ["id"], "", [], "id") == "id"
    assert creation.shown_field({"single_selection_expression": '"gone"'}, ["id"], "", [], "id") == "id"


def _panel(module_id, *rows):
    return {"id": module_id, "title": module_id, "rows": [dict(id=f"{module_id}.w{n}", kind=kind, layer_id=layer)
                                                          for n, (kind, layer) in enumerate(rows, 1)]}


def test_the_exploration_panel_is_the_first_with_a_choice_on_the_layer():
    modules = [_panel("m1", ("range", "L")), _panel("m2", ("pick", "M"), ("pick", "L")), _panel("m3", ("pick", "L"))]
    on = lambda layer: (lambda row: row["layer_id"] == layer)  # noqa: E731 - the layer of each row, by its id
    assert creation.exploration_panel(modules, "L", on("L")) == "m2"
    assert creation.exploration_panel(modules, "N", on("N")) is None


def test_a_title_taken_is_numbered():
    modules = [{"id": "m1", "title": "Aménités"}, {"id": "m2", "title": "Aménités 2"}]
    assert creation.unique_title(modules, "aménités") == "aménités 3"
    assert creation.unique_title(modules, "Zones") == "Zones"
    long = "x" * model.MAX_TITLE
    numbered = creation.unique_title([{"id": "m1", "title": long}], long + "yz")
    assert numbered == "x" * (model.MAX_TITLE - 2) + " 2" and len(numbered) <= model.MAX_TITLE


def test_the_widget_of_explore_is_a_list_of_one():
    widget = creation.explore_widget("L", "nom", "")
    assert widget == dict(kind="pick", layer="L", field="nom", key="nom", mode="single_selection")
    assert creation.explore_widget("L", "nom", "id")["key"] == "id"


def test_a_field_gets_the_widget_of_its_kind():
    from core.modules import profile

    def field(kind, distinct=None, name="f", low=0.0, high=None):
        values = tuple(range(distinct)) if distinct is not None and distinct <= profile.MAX_VALUES else None
        return profile.FieldProfile(name, kind=kind, distinct=distinct, values=values, null_share=0.0, minimum=low,
                                    maximum=high if high is not None else distinct)

    assert creation.field_widget("L", field(profile.DATE, name="jour"), "jour") == dict(
        kind="period", layer="L", field="jour")
    for kind in (profile.INTEGER, profile.REAL):
        assert creation.field_widget("L", field(kind, 300), "f")["kind"] == "range"
    assert creation.field_widget("L", field(profile.TEXT, 4, "type"), "type") == dict(
        kind="values", layer="L", field="type")
    assert creation.field_widget("L", field(profile.BOOLEAN, 2), "f")["kind"] == "values"
    # Too many to tick, or not read: « Choose » with no key asked, which then chooses by the values of the field
    # when they are few, else by the key (``chooser_rows._key``): a category not read still filters by its values
    pick = dict(kind="pick", layer="L", field="nom", mode="single_selection")
    for many in (field(profile.TEXT, 300, "nom"), field(profile.TEXT, None, "nom"), None):
        assert creation.field_widget("L", many, "nom") == pick


def test_a_number_without_a_span_is_no_range():
    """Review of 22/12/2026: a range refuses a field whose features all have the same number (a layer filtered down
    to one feature), or none: values when they are few, else « Choose »."""
    from core.modules import profile
    one = profile.FieldProfile("id", kind=profile.INTEGER, distinct=1, values=(7,), null_share=0.0, minimum=7.0,
                               maximum=7.0)
    assert creation.field_widget("L", one, "id")["kind"] == "pick"
    empty = profile.FieldProfile("id", kind=profile.REAL, distinct=0, values=(), null_share=1.0)
    assert creation.field_widget("L", empty, "id")["kind"] == "pick"


def test_the_figures_panel_of_a_layer():
    same = lambda row: row.get("layer_id") == "L"  # noqa: E731
    count = dict(id="w1", kind="stat", aggregate="count", layer_id="L")
    modules = [
        dict(id="m1", place="top", rows=[count]),  # above: not a panel of figures
        dict(id="m2", place="bottom", rows=[count, dict(id="w2", kind="pick", layer_id="L")]),  # it chooses
        dict(id="m3", place="bottom", rows=[dict(count, aggregate="sum")]),
        dict(id="m4", place="bottom", rows=[count, dict(id="w3", kind="chart", layer_id="L")]),
    ]
    assert creation.figures_panel(modules, "L", same) == "m4"
    assert creation.figures_panel(modules[:3], "L", same) is None


def test_a_copy_is_proposed_as_its_title_and_copy():
    """« Duplicate » proposes « X (copy) » (« Autour », 22/12/2026): its title shortened to keep « (copy) » within the
    room of a title, then numbered when taken, as every title made from the menu of « + »."""
    modules = [{"id": "m1", "title": "Zones"}]
    assert creation.copy_title(modules, "Zones") == "Zones (copy)"
    assert creation.copy_title(modules, "Zones", "{} (copie)") == "Zones (copie)"
    long = "Aménités de la commune"  # 22 characters: « (copy) » would not fit
    proposed = creation.copy_title(modules, long)
    assert proposed.endswith(" (copy)") and len(proposed) <= model.MAX_TITLE and proposed.startswith("Aménités")
    assert creation.copy_title(modules + [{"id": "m2", "title": "Zones (copy)"}], "Zones") == "Zones (copy) 2"
    assert creation.copy_title(modules, "Zones", "a translation that lost its place") == "Zones (copy)"


def test_a_numbered_copy_keeps_its_copy_whole():
    """A copy of a long title, taken already, is numbered after « (copy) », never through it (review of PR 4)."""
    for title in ("Zones inondables", "Aménités de la commune"):
        first = creation.copy_title([{"id": "m1", "title": title}], title)
        modules = [{"id": "m1", "title": title}, {"id": "m2", "title": first}]
        second = creation.copy_title(modules, title)
        assert second.endswith(" (copy) 2") and len(second) <= model.MAX_TITLE, second
        for number in range(3, 12):
            modules.append({"id": f"m{number}", "title": creation.copy_title(modules, title)})
        tenth = modules[-1]["title"]
        assert tenth.endswith(" (copy) 10") and len(tenth) <= model.MAX_TITLE, tenth
        assert len({module["title"].casefold() for module in modules}) == len(modules)


def test_a_translation_with_other_braces_says_it_in_english():
    """Braces other than its place, or words that leave no room for the title, would break the dialog of the copy:
    the copy is then proposed in English (review of PR 4)."""
    modules = [{"id": "m1", "title": "Zones"}]
    for words in ("{} ({copie})", "{}{", "{0} (copie)", "}{} (copie)", "{} (une copie de ce panneau-là)"):
        assert creation.copy_title(modules, "Zones", words) == "Zones (copy)", words


def test_filter_by_lists_what_one_reads_before_the_keys():
    """« fid, id, quartier_id » came before « Nom, Type, Note » (audit of 23/12/2026, B6): the keys last."""
    names = ["fid", "id", "quartier_id", "Nom", "Type", "Note"]
    order, keys_at = creation.readable_first(names)
    assert [names[index] for index in order] == ["Nom", "Type", "Note", "fid", "id", "quartier_id"] and keys_at == 3
    # nothing named like a key: the order of the layer, no line
    assert creation.readable_first(["nom", "type"]) == ([0, 1], 2)
    # keys alone (a table of links): the order of the layer, no line above its first field
    assert creation.readable_first(["id", "rue_id", "gid"]) == ([0, 1, 2], 0)
    assert creation.readable_first([]) == ([], 0)
    # « identite » and « idee » are read: only what is named like a key goes last
    mixed = ["id_troncon", "identite", "uuid", "idee"]
    order, keys_at = creation.readable_first(mixed)
    assert [mixed[index] for index in order] == ["identite", "idee", "id_troncon", "uuid"] and keys_at == 2
