"""The spatial filter row of a panel is bounded project data, independent of Qt and QGIS."""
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
                                   buffer_segments=5, buffer_value_expression="", use_centroids_source_layer=False,
                                   simplify_tolerance=0.0)
    assert tuple(row["settings"]) == spatial.SETTING_KEYS


def _stored(**change):
    return dict(make_spatial(BASE, targets=TARGETS), **change)


def _setting(**change):
    return _stored(settings=dict(_stored()["settings"], **change))


@pytest.mark.parametrize("stored", [
    _stored(mode="all"),
    _setting(geometric_predicates=["Near"]),
    _setting(geometric_predicates=[]),
    _setting(source_layer_combine_operator="XOR"),
    _setting(other_layers_combine_operator="NAND"),
    _setting(buffer_type="Pointy"),
    _setting(buffer_segments=0),
    _setting(buffer_segments=101),
    _setting(buffer_value=MAX_BUFFER + 1),
    _setting(buffer_value=-MAX_BUFFER - 1),
    _setting(buffer_value=float("nan")),
    _stored(targets=[]),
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
        make_spatial(BASE, targets=[])


def test_chosen_keys_are_bounded_and_unique():
    keys = list(range(150)) + list(range(100)) + list(range(150, 250))
    assert len(keys) == 350
    cleaned = clean_spatial(_stored(chosen=keys), BASE)
    assert cleaned["chosen"] == list(range(200))


def test_by_layer_is_kept_verbatim():
    by_layer = {"L2": {"expression": '"name"', "chosen": [1]}}
    assert clean_spatial(_stored(by_layer=by_layer), BASE)["by_layer"] == by_layer
    assert clean_spatial(_stored(by_layer=[1]), BASE)["by_layer"] == {}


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
    row = dict(_stored(), chosen=[1])
    tab = dict(model.make_module([], "Zones"), rows=[row])
    reference = settings(tab)
    for change in (dict(title="Other"), dict(show_title=False), dict(collapsed=True), dict(icon="history.png"),
                   dict(layer_name="Renamed")):
        assert settings(dict(tab, rows=[dict(row, **change)])) == reference
    other = dict(row, settings=dict(row["settings"], geometric_predicates=["Are within"]))
    assert settings(dict(tab, rows=[other])) != reference
    assert settings(dict(tab, rows=[dict(row, on=False)])) != reference
