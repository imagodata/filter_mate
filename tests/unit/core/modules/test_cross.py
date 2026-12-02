"""Cross rows are bounded project data, independent of Qt and QGIS."""
import pytest

from core.modules import kinds, model
from core.modules.cross import clean_cross, fingerprint, make_cross, summary_cross
from core.modules.errors import WidgetError

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w1", kind="cross", layer_id="zones", layer_name="Zones", title="Zone", field="")
GOOD = dict(key="id", display="name", targets=[dict(layer_id="cables", layer_name="Cables", centroid=True)])


def test_cross_round_trips_through_the_project_and_stays_out_of_dashboard():
    row = make_cross(BASE, **GOOD)
    assert row["chosen"] == [] and row["predicates"] == ["Intersect"]
    tab = model.with_row([model.make_module([], "Zones")], "m1", row)
    assert model.parse(model.dumps(tab))[0] == tab
    assert "cross" in kinds.names() and "cross" not in kinds.names(dashboard=True)


@pytest.mark.parametrize("change", [dict(targets=[]), dict(targets=[dict(layer_id="zones")]),
                                    dict(predicates=["Near"]), dict(buffer=-1), dict(buffer=float("nan")),
                                    dict(buffer=10 ** 400),
                                    dict(key=""), dict(targets=[dict(layer_id=str(n)) for n in range(51)])])
def test_invalid_cross_configuration_is_refused(change):
    with pytest.raises(WidgetError):
        make_cross(BASE, **dict(GOOD, **change))


def test_stored_keys_are_bounded_and_not_disclosed_without_permission():
    row = dict(make_cross(BASE, **GOOD), chosen=list(range(300)))
    assert len(clean_cross(row, BASE)["chosen"]) == 200
    summary = summary_cross(row, False)
    assert summary["chosen"] == 300 and summary["targets"] == ["Cables"]
    assert summary_cross(row, True)["chosen"] == list(range(300))


def test_filter_fingerprint_uses_the_actual_subset():
    assert fingerprint("") == ""
    assert len(fingerprint('"id" IN (1)')) == 16
    assert fingerprint('"id" IN (1)') != fingerprint('"id" IN (2)')
