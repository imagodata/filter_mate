"""The spatial filter row of a panel is bounded project data, independent of Qt and QGIS."""
import ast
import importlib.util
import pathlib

import pytest

from core.agent.panel_options import MAX_BUFFER
from core.modules import kinds, model, spatial
from core.modules.apply_plan import settings
from core.modules.errors import WidgetError
from core.modules.spatial import clean_spatial, make_spatial, summary_spatial
from filtermate_core.domain.filter_options import BUFFER_TYPES, COMBINE_OPERATORS, PREDICATE_LABELS

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w1", kind="spatial", layer_id="zones", layer_name="Zones", title="Zone", field="")
TARGETS = [dict(layer_id="cables", layer_name="Cables", centroid=True), dict(layer_id="poles", layer_name="Poles")]


def _row(**change):
    return dict(BASE, **change)


def test_a_spatial_row_keeps_its_choice_targets_and_settings():
    own = dict(geometric_predicates=["Intersect", "Are within"], source_layer_combine_operator="AND NOT",
               other_layers_combine_operator="OR", buffer_value=-12.5, buffer_type="Flat", buffer_segments=8,
               buffer_value_expression='"width"', use_centroids_source_layer=True, simplify_tolerance=2.0)
    row = make_spatial(BASE, mode=spatial.CUSTOM, expression='"name" = \'a\'', key="id", key_numeric=False,
                       targets=TARGETS, settings=own, filter_source=False)
    assert row["settings"] == own and row["chosen"] == [] and row["by_layer"] == {}
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True),
                              dict(layer_id="poles", layer_name="Poles", centroid=False)]
    assert row["mode"] == spatial.CUSTOM and row["key_numeric"] is False and row["filter_source"] is False
    row["chosen"] = [1, "a"]
    row["by_layer"] = {"L2": {"expression": '"name"', "chosen": [1]}}
    assert clean_spatial(row, BASE) == row
    tab = model.with_row([model.make_module([], "Zones")], "m1", row)
    assert model.parse(model.dumps(tab))[0] == tab
    assert "spatial" in kinds.names() and "spatial" not in kinds.names(dashboard=True)
    assert kinds.get("spatial").role == kinds.SPATIAL == "spatial"


def test_the_defaults_of_the_settings():
    row = make_spatial(BASE, targets=TARGETS)
    assert row["mode"] == spatial.MULTIPLE and row["filter_source"] is True and row["key_numeric"] is True
    assert row["settings"] == dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                                   other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round",
                                   buffer_segments=8, buffer_value_expression="", use_centroids_source_layer=False,
                                   simplify_tolerance=0.0)
    assert tuple(row["settings"]) == spatial.SETTING_KEYS


def _stored(**change):
    return dict(make_spatial(BASE, targets=TARGETS), **change)


def _setting(**change):
    return _stored(settings=dict(_stored()["settings"], **change))


@pytest.mark.parametrize("stored", [
    _stored(mode="all"),
    _setting(geometric_predicates=["Near"]),
    _setting(geometric_predicates="Intersect"),
    _setting(source_layer_combine_operator="XOR"),
    _setting(other_layers_combine_operator="NAND"),
    _setting(buffer_type="Pointy"),
    _setting(buffer_segments=0),
    _setting(buffer_segments=101),
    _setting(buffer_value=MAX_BUFFER + 1),
    _setting(buffer_value=-MAX_BUFFER - 1),
    _setting(buffer_value=float("nan")),
    _stored(targets=[dict(layer_id=str(n)) for n in range(51)]),
    _stored(targets=[dict(layer_id="zones")]),
    _stored(filter_source="yes"),
])
def test_clean_refuses(stored):
    assert clean_spatial(stored, BASE) is None


def test_the_edges_are_accepted_and_make_raises():
    assert clean_spatial(_setting(buffer_segments=100, buffer_value=-MAX_BUFFER), BASE) is not None
    assert clean_spatial(_stored(targets=[dict(layer_id=str(n)) for n in range(50)]), BASE) is not None
    assert PREDICATE_LABELS[0] and set(COMBINE_OPERATORS) and set(BUFFER_TYPES)
    with pytest.raises(WidgetError):
        make_spatial(BASE, targets=[dict(layer_id=str(n)) for n in range(51)])


def test_a_spatial_filter_can_wait_for_its_layers_to_filter():
    """Decided on 20/12/2026: a duo of « + » filters the layers the user ticks, none by default, as FILTERING lists
    its own. The row is kept with no target, and says to tick them (``SpatialRow``)."""
    assert clean_spatial(_stored(targets=[]), BASE)["targets"] == []
    row = make_spatial(BASE, targets=[])
    assert row["targets"] == [] and clean_spatial(row, BASE) == row
    tab = model.with_row([model.make_module([], "Zones")], "m1", row)
    assert model.parse(model.dumps(tab))[0] == tab
    assert summary_spatial(row, True)["targets"] == []


def test_a_spatial_filter_with_no_layer_ticked_chooses_and_is_no_step():
    """Review of 20/12/2026: its choice stays a choice (its chip, the selection on the map), and it is no step of
    any pass. Counted as one, its panel went before the others, took the layers of none over, and a duo read its
    figures as those of a filter that runs."""
    waiting = make_spatial(BASE, mode=spatial.MULTIPLE, key="id", targets=[])
    waiting = dict(waiting, chosen=[3])
    ticked = dict(waiting, targets=[dict(layer_id="cables", layer_name="Cables", centroid=False)])
    assert spatial.chooses(waiting) and not spatial.acts(waiting)
    assert spatial.chooses(ticked) and spatial.acts(ticked)
    assert not spatial.acts(dict(ticked, chosen=[]))  # layers ticked, nothing chosen: no step either
    assert not spatial.takes_over([waiting]) and spatial.takes_over([waiting, ticked])
    tab = model.with_row([model.make_module([], "Zones")], "m1", waiting)[0]
    assert settings(tab) == settings(dict(tab, rows=[]))  # nothing waits for Filter
    assert settings(dict(tab, rows=[ticked])) != settings(tab)  # a layer ticked: its filter waits


def test_layers_ticked_in_a_row_that_holds_no_choice_are_no_choice_made_in_its_panel():
    row = make_spatial(BASE, mode=spatial.MULTIPLE, key="id", targets=[])
    ticked = dict(row, targets=[dict(layer_id="cables", layer_name="Cables", centroid=False)])
    assert spatial.ticks_only(row, ticked) and spatial.ticks_only(ticked, row)
    assert not spatial.ticks_only(row, row)  # nothing ticked
    assert not spatial.ticks_only(dict(row, chosen=[3]), dict(ticked, chosen=[3]))  # it chooses: its filter waits
    assert not spatial.ticks_only(row, dict(ticked, chosen=[3]))  # a choice made too
    assert not spatial.ticks_only(dict(kind="values", chosen=[]), dict(kind="values", chosen=["a"]))


def test_no_predicate_checked_is_intersect():
    """Spec §2: « aucun prédicat coché = Intersect ». The editor saves none checked, the row keeps Intersect."""
    assert clean_spatial(_setting(geometric_predicates=[]), BASE)["settings"]["geometric_predicates"] == ["Intersect"]
    row = make_spatial(BASE, targets=TARGETS, settings=dict(geometric_predicates=[]))
    assert row["settings"]["geometric_predicates"] == ["Intersect"]


def test_chosen_keys_are_bounded_and_unique():
    keys = list(range(150)) + list(range(100)) + list(range(150, 250))
    assert len(keys) == 350
    cleaned = clean_spatial(_stored(chosen=keys), BASE)
    assert cleaned["chosen"] == list(range(200))


def test_by_layer_keeps_its_contents_within_bounds():
    by_layer = {"L2": {"expression": '"name"', "chosen": [1]}}
    assert clean_spatial(_stored(by_layer=by_layer), BASE)["by_layer"] == by_layer
    assert clean_spatial(_stored(by_layer=[1]), BASE)["by_layer"] == {}
    kept = clean_spatial(_stored(by_layer={"ok": {}, "bad": [1], "also": "x", 3: {}, "x" * 201: {},
                                           "x" * 200: {"a": 1}}), BASE)["by_layer"]
    assert kept == {"ok": {}, "x" * 200: {"a": 1}}
    many = {f"L{n}": {"n": n} for n in range(80)}
    assert list(clean_spatial(_stored(by_layer=many), BASE)["by_layer"]) == list(many)[:50]


def test_display_expressions_are_those_that_select_nothing():
    for expression in ("", "  ", '"name"', "COALESCE(\"a\", '<NULL>')", "upper(\"a\")", '"a" + "b"'):
        assert spatial.is_display_expression(expression), expression
    for expression in ('"name" = \'a\'', '"n" > 3', '"n" IN (1, 2)', '"a" IS NULL'):
        assert not spatial.is_display_expression(expression), expression


@pytest.mark.parametrize("module", ["spatial_row", "pick_control"])
def test_the_example_given_of_a_selection_is_one_qgis_reads(module):
    """The panels proposed starts_with("name", 'A') = true, a function QGIS does not have (2026-12-28)."""
    path = pathlib.Path(__file__).resolve().parents[4] / "ui" / "widgets" / f"{module}.py"
    (said,) = [node.value for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
               if isinstance(node, ast.Constant) and str(node.value).startswith("Not read as a selection")]
    example = said.split("such as ")[1].rstrip(".")
    assert example == "regexp_match(\"name\", '^A')" and not spatial.is_display_expression(example)


def test_the_summary_shares_keys_only_with_permission():
    row = dict(_stored(), chosen=[1, 2])
    assert summary_spatial(row, False)["chosen"] == 2
    shown = summary_spatial(row, True)
    assert shown["chosen"] == [1, 2] and shown["targets"] == ["Cables", "Poles"]


def test_modes_are_those_of_the_native_choice():
    # Loaded by path: the adapters package imports beyond the plugin root outside QGIS.
    path = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "native_filter" / "choice.py"
    loaded = importlib.util.spec_from_file_location("fm_choice_modes_test", path)
    choice = importlib.util.module_from_spec(loaded)
    loaded.loader.exec_module(choice)
    assert spatial.MODES == choice.MODES
    assert (spatial.SINGLE, spatial.MULTIPLE, spatial.CUSTOM) == choice.MODES


def test_settings_fingerprint_ignores_display_only():
    row = dict(_stored(), key="id", chosen=[1])
    tab = dict(model.make_module([], "Zones"), rows=[row])
    reference = settings(tab)
    for change in (dict(title="Other"), dict(show_title=False), dict(collapsed=True), dict(icon="history.png"),
                   dict(layer_name="Renamed")):
        assert settings(dict(tab, rows=[dict(row, **change)])) == reference
    other = dict(row, settings=dict(row["settings"], geometric_predicates=["Are within"]))
    assert settings(dict(tab, rows=[other])) != reference
    assert settings(dict(tab, rows=[dict(row, on=False)])) != reference


def _filtering(**change):
    row = make_spatial(BASE, targets=TARGETS, settings=change.pop("settings", None))
    return spatial.filtering_settings(row, change.pop("ids", ["cables", "poles"]))


def test_filtering_settings_deduce_has_keys():
    plain = _filtering()
    assert plain["layers_to_filter"] == ["cables", "poles"] and plain["has_layers_to_filter"] is True
    assert plain["has_geometric_predicates"] is True and plain["geometric_predicates"] == ["Intersect"]
    assert plain["has_buffer_value"] is False and plain["buffer_value_property"] is False
    assert plain["has_buffer_type"] is False and plain["has_combine_operator"] is False
    assert plain["centroid_layers"] == ["cables"] and plain["use_centroids_distant_layers"] is True
    assert all(plain[key] == spatial.DEFAULT_SETTINGS[key] for key in spatial.SETTING_KEYS)
    buffered = _filtering(settings=dict(buffer_value=5.0))
    assert buffered["has_buffer_value"] is True and buffered["has_buffer_type"] is True
    assert buffered["buffer_value_property"] is False
    expression = _filtering(settings=dict(buffer_value_expression='"width"'))
    assert expression["has_buffer_value"] is True and expression["buffer_value_property"] is True
    assert expression["has_buffer_type"] is True
    assert _filtering(settings=dict(other_layers_combine_operator="OR"))["has_combine_operator"] is True
    assert _filtering(settings=dict(source_layer_combine_operator="AND"))["has_combine_operator"] is True


def test_a_side_with_replace_beside_an_operator_is_read_as_and_by_the_engine():
    """« — » on one side, an operator on the other: FILTERING's engine reads « — » as AND then, the pass clears
    the layers of that side (``replacing``); the settings say AND there rather than leave it to the engine (I1)."""
    mixed = _filtering(settings=dict(source_layer_combine_operator="", other_layers_combine_operator="OR"))
    assert mixed["has_combine_operator"] is True
    assert (mixed["source_layer_combine_operator"], mixed["other_layers_combine_operator"]) == ("AND", "OR")
    other = _filtering(settings=dict(source_layer_combine_operator="AND NOT", other_layers_combine_operator=""))
    assert (other["source_layer_combine_operator"], other["other_layers_combine_operator"]) == ("AND NOT", "AND")
    plain = _filtering()
    assert plain["has_combine_operator"] is False
    assert (plain["source_layer_combine_operator"], plain["other_layers_combine_operator"]) == ("", "")
    row = make_spatial(BASE, targets=TARGETS, settings=dict(other_layers_combine_operator="OR"))
    assert spatial.replacing(row) == (True, False)
    assert spatial.replacing(make_spatial(BASE, targets=TARGETS)) == (True, True)


def test_filtering_settings_list_only_the_targets_given_and_their_centroids():
    none = _filtering(ids=[])
    assert none["layers_to_filter"] == [] and none["has_layers_to_filter"] is False
    assert none["centroid_layers"] == [] and none["use_centroids_distant_layers"] is False
    assert _filtering(ids=["poles"])["centroid_layers"] == []
    assert _filtering(ids=["poles", "cables"])["centroid_layers"] == ["cables"]


# Every key of ``filtering`` the native engine reads (FilterEngineTask and its builders): filter_config_builder
# (combine operators), layer_organizer / filtering_orchestrator / initialization_handler (targets, predicates),
# source_subset_buffer_builder (buffer, centroids), backend_expression_builder (centroid_layers), cleanup_handler /
# filter_task / spatialite filter_executor (buffer_type). native_filter_parameters lays the panel's settings over the
# FILTERING entry of the source: a key missing here would come from FILTERING's state of that layer.
ENGINE_KEYS = ("has_combine_operator", "source_layer_combine_operator", "other_layers_combine_operator",
               "has_layers_to_filter", "layers_to_filter", "has_geometric_predicates", "geometric_predicates",
               "has_buffer_value", "buffer_value", "buffer_value_property", "buffer_value_expression",
               "has_buffer_type", "buffer_type", "buffer_segments", "use_centroids_source_layer",
               "use_centroids_distant_layers", "centroid_layers", "has_simplify_tolerance", "simplify_tolerance")


def test_filtering_settings_give_every_key_the_engine_reads():
    assert set(ENGINE_KEYS) <= set(_filtering())
    assert set(ENGINE_KEYS) <= set(_filtering(ids=[]))


def test_the_feature_before_or_after_goes_by_the_list_as_shown_and_stops_at_its_ends():
    shown = [30, 10, 20]  # the order of the list, not of the ids
    assert spatial.neighbour(shown, 10, 1) == 20 and spatial.neighbour(shown, 10, -1) == 30
    assert spatial.neighbour(shown, 20, 1) is None  # the end: no walking round
    assert spatial.neighbour(shown, 30, -1) is None
    assert spatial.neighbour(shown, None, 1) == 30 and spatial.neighbour(shown, None, -1) == 20  # nothing chosen
    assert spatial.neighbour(shown, 99, 1) == 30  # a choice the list does not show (the stage of a pass)
    assert spatial.neighbour([], None, 1) is None and spatial.neighbour([7], 7, 1) is None


def test_a_name_typed_chooses_the_equal_one_then_the_one_it_starts_then_the_one_it_is_in():
    names = ["Zone 112", "Zone 12 bis", "Zone 12", "Old zone 12"]
    assert spatial.typed_match(names, "zone 12") == 2  # equal, whatever the case
    assert spatial.typed_match(names, " Zone 1") == 0  # starts with it: the first of the list
    assert spatial.typed_match(names, "old") == 3
    assert spatial.typed_match(names, "ne 12 b") == 1  # contains it
    assert spatial.typed_match(names, "nowhere") is None
    assert spatial.typed_match(names, "  ") is None and spatial.typed_match([], "a") is None
    assert spatial.typed_match(["Zone 130", " Zone 13 "], "zone 13") == 1  # the spaces around a name do not count


def test_a_panel_whose_spatial_filter_is_on_and_chooses_takes_its_targets_over():
    chosen = dict(kind="spatial", mode=spatial.MULTIPLE, key="id", chosen=["1"],
                  targets=[dict(layer_id="roads", layer_name="Roads", centroid=False)])
    assert spatial.takes_over([dict(kind="range"), chosen])
    assert not spatial.takes_over([dict(kind="range"), dict(chosen, on=False)])  # turned off: a step of no pass
    assert not spatial.takes_over([dict(chosen, chosen=[])])  # nothing chosen: it filters nothing
    assert not spatial.takes_over([dict(chosen, targets=[])])  # no layer to filter ticked: it has no target to take
    assert not spatial.takes_over([dict(kind="values", chosen=["a"])]) and not spatial.takes_over(None)


def test_the_targets_of_a_form_saved_keep_their_place_and_those_away_stay():
    """Review of 20/12/2026: saved from the form, which lists the layers of the project by name, the targets whose
    layer is away were dropped and the others reordered."""
    def target(name, centroid=False, **more):
        return dict(layer_id=name, layer_name=name.title(), centroid=centroid, **more)
    here = {"roads", "plots", "lakes", "new-poles", "zones"}

    def stands_for(stored):
        if stored["layer_id"] in here:
            return stored["layer_id"]
        return {"Poles": "new-poles"}.get(stored["layer_name"])  # taken away and added again: found by its name
    stored = [target("roads"), target("gone"), target("poles", True), target("plots")]
    asked = [target("lakes"), dict(target("new-poles"), layer_name="Poles"), target("roads", True)]  # by name
    saved = spatial.form_targets(stored, asked, stands_for, "zones")
    assert saved == [target("roads", True), target("gone"), dict(target("new-poles"), layer_name="Poles"),
                     target("lakes")]  # « plots » was unticked; what is new comes last
    assert spatial.form_targets(stored[:2], [target("roads")], stands_for) == stored[:2], "nothing changed: the same"
    assert spatial.form_targets([], asked, stands_for) == asked and spatial.form_targets(stored, [], stands_for) == [
        target("gone")]
    # Never the source, asked or kept; never more than the row takes: the last ones away go first
    assert spatial.form_targets([target("zones"), target("away-zones")], [target("zones"), target("roads")],
                                stands_for, "zones") == [target("away-zones"), target("roads")]
    assert spatial.form_targets([target("gone")], [target("zones")], lambda stored: None, "gone") == [target("zones")]
    assert spatial.form_targets([target("gone"), target("gone", True)], [], lambda stored: None) == [target("gone")]
    many = [target("l%d" % n) for n in range(spatial.MAX_TARGETS)]
    full = spatial.form_targets([target("gone"), many[0], target("gone-too")], many, lambda stored: (
        stored["layer_id"] if stored["layer_id"].startswith("l") else None))
    assert full == many and clean_spatial(make_spatial(BASE, targets=full), BASE) is not None
    assert spatial.form_targets([target("gone"), target("gone-too")], many[:-1], lambda stored: None) == [
        target("gone")] + many[:-1]
