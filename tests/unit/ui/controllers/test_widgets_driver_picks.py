"""Every host composes only its currently built chart choices, independently of filter writes."""
import importlib
import types

import pytest

from . import test_widgets_driver as support

env = support.env
pytestmark = pytest.mark.unit


def picked(value):
    return dict(values=[value], others=False, named=[value])


class Host(support.Host):
    def __init__(self, name, rows, choices=None):
        super().__init__(name, rows)
        self.choices = choices or {}
        self.picks_changed = support.Signal()

    def picks(self):
        return self.choices


@pytest.fixture
def selection(env, monkeypatch):
    module = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    module.quote_field = lambda value: '"' + value + '"'
    module.quote_value = lambda value: "'" + str(value).replace("'", "''") + "'"
    calls = []

    def select(layer, expression):
        calls.append((layer, expression))
        if layer is not None:
            layer.selected_expression = expression
        return layer is not None

    monkeypatch.setattr(module, "select", select)
    rows = [dict(id="c1", kind="chart", layer_id="L", field="type"),
            dict(id="c2", kind="chart", layer_id="L", field="commune"),
            dict(id="c3", kind="chart", layer_id="M", field="other")]
    host = Host("module", rows)
    env.driver.add_host(host)
    return types.SimpleNamespace(module=module, calls=calls, host=host)


def test_two_charts_of_a_layer_cross(env, selection):
    selection.host.choices = {"c1": picked("école"), "c2": picked("Lyon")}
    selection.host.picks_changed.emit("c2")
    assert env.layer.selected_expression == '("type" IN (\'école\')) AND ("commune" IN (\'Lyon\'))'
    assert len(selection.calls) == 1
    selection.host.save_widgets.assert_not_called()


def test_another_layer_is_left_alone(env, selection):
    selection.host.choices = {"c1": picked("école"), "c3": picked("elsewhere")}
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == '("type" IN (\'école\'))'


def test_a_rebuilt_control_has_no_choice(env, selection):
    selection.host.choices = {"c1": picked("école"), "c2": picked("Lyon")}
    selection.host.picks_changed.emit("c2")
    selection.host.choices.pop("c1")
    selection.host.picks_changed.emit("c2")
    assert env.layer.selected_expression == '("commune" IN (\'Lyon\'))'


def test_last_choice_cleared_clears_the_selection(env, selection):
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    selection.host.choices.clear()
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == ""


def test_layer_gone_is_safe(env, selection):
    env.adapter.widget_layer = lambda row: None
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert selection.calls == [(None, '("type" IN (\'école\'))')]


def test_removed_host_disconnects_its_pick_signal(env, selection):
    env.driver.remove_host("module")
    selection.host.picks_changed.emit("c1")
    assert selection.calls == [] and selection.host.picks_changed.slots == []


def test_unknown_row_is_ignored(env, selection):
    selection.host.picks_changed.emit("gone")
    assert selection.calls == []


def test_another_host_does_not_constrain_the_clicked_host(env, selection):
    other = Host("another", selection.host.rows, {"c2": picked("Paris")})
    env.driver.add_host(other)
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == '("type" IN (\'école\'))'


class _Native:
    """What Filter of FILTERING left under panels, as ``NativeDuo`` tells it."""

    def __init__(self, driver, made, back, kept=(), refused=()):
        self.driver, self.made, self.back, self.kept, self.refused = driver, dict(made), dict(back), set(kept), refused
        self.asked, self.nothing = [], set()

    def chooses(self, host, source):
        return source not in self.nothing

    def made_by(self, hosts):
        return {source: host for source, host in self.made.items() if host in hosts}

    def left_by(self, host):
        return {source: ("x",) for source, origin in self.made.items() if origin == host and source in self.kept}

    def taken_back(self, hosts, sources):
        return {layer: before for source in sources if self.made.get(source) in hosts
                for layer, before in self.back[source].items()}

    def give_back(self, filters):
        driver = self.driver
        self.asked.append((dict(filters), {name: driver._selecting.get(name, {}).get("host") for name in filters},
                           sorted(name for name in filters if name in driver._last_selected)))
        done = [name for name in filters if name not in self.refused]
        for source in list(self.made):
            if source in done:
                del self.made[source]
        return done


def test_a_choice_that_changes_takes_back_first_the_filter_filtering_made_from_the_one_of_before(env, selection):
    """Decided by the user on 20/12/2026 (« Toutes ses barres »): the chart keeps all its bars after Filter of
    FILTERING under its panel. Another bar clicked, its features are hidden by the filter of the choice of before:
    that filter is taken back first, as the choice of this host, whose charts keep what was just clicked."""
    driver = env.driver
    native = driver._dock._fm_native = _Native(driver, {"L": "module", "L2": "module"},
                                               {"L": {"L": "", "T": '"mine" = 1'}, "L2": {"L2": ""}})
    driver._last_selected.update(L=("module", frozenset({1})), T=("module", frozenset({4})))
    driver._under.update(L="", T="")
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    # Before anything is selected, under the name of the host, the selections of before forgotten. The filter made
    # from a choice on another layer of the panel still holds (review of 20/12/2026: it went with it)
    assert native.asked == [({"L": "", "T": '"mine" = 1'}, {"L": "module", "T": "module"}, [])]
    assert env.layer.selected_expression == '("type" IN (\'école\'))'
    assert "L" not in driver._selecting and "T" not in driver._selecting and "L2" in native.made
    selection.host.picks_changed.emit("c1")
    assert len(native.asked) == 1, "nothing left by Filter on that layer: nothing to take back"
    selection.host.choices = {"c3": picked("elsewhere")}
    selection.host.picks_changed.emit("c3")
    assert len(native.asked) == 1, "a choice on a layer Filter made nothing from"
    driver._dock._fm_native = None
    selection.host.picks_changed.emit("c1")
    assert len(native.asked) == 1


def test_nothing_is_taken_back_while_the_host_still_chooses_what_the_filter_was_made_from(env, selection):
    """Review of 20/12/2026: a widget folded, a field changed ask for the selection again; nothing new is chosen."""
    driver = env.driver
    native = driver._dock._fm_native = _Native(driver, {"L": "module"}, {"L": {"L": ""}}, kept={"L"})
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert native.asked == []
    native.kept.clear()
    selection.host.picks_changed.emit("c1")
    assert len(native.asked) == 1


def test_a_choice_only_taken_back_leaves_the_filter_made_from_it(env, selection):
    """« Its cross takes the choice back, the filter stays » (``check_choice_follow``, the rule of before the panel
    kept its bars): the cross of a criterion in the band, a bar clicked again choose nothing new. The filter was
    given back with the choice, and the band of the panel lost its « Unfilter »."""
    driver = env.driver
    native = driver._dock._fm_native = _Native(driver, {"L": "module"}, {"L": {"L": ""}})
    native.nothing.add("L")
    selection.host.choices = {}
    selection.host.picks_changed.emit("c1")
    assert native.asked == [] and "L" in native.made
    native.nothing.clear()  # another bar: something is chosen again
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert len(native.asked) == 1


def test_a_filter_that_is_not_given_back_leaves_the_selection_as_it_was_known(env, selection):
    """Review of 20/12/2026: FilterMate busy, FILTERING being rearranged. The selection of the panel was forgotten
    all the same: a list taken back to nothing left it on the map, as one made by hand."""
    driver = env.driver
    native = driver._dock._fm_native = _Native(driver, {"L": "module"}, {"L": {"L": "", "T": ""}}, refused=("L", "T"))
    driver._last_selected.update(L=("module", frozenset({1})), T=("module", frozenset({4})))
    driver._under.update(L="", T='"g" = 1')
    driver._through.add("T")
    driver._free("module", "L")
    assert len(native.asked) == 1
    assert driver._last_selected == {"L": ("module", frozenset({1})), "T": ("module", frozenset({4}))}
    assert driver._under == {"L": "", "T": '"g" = 1'} and driver._through == {"T"} and not driver._selecting


def test_a_choice_on_a_layer_that_leads_to_the_filtered_one_takes_its_filter_back(env, selection):
    """Review of 20/12/2026: a chart on the visits, a list of districts change what is selected of the places.
    The filter Filter made from the places chosen before hid them."""
    driver = env.driver
    native = driver._dock._fm_native = _Native(driver, {"L": "module", "L2": "module"},
                                               {"L": {"L": ""}, "L2": {"L2": ""}})
    reading = types.SimpleNamespace(joined=lambda here, there: (here, there) == ("M", "L"),
                                    covers=lambda layer_id: False, layers=(), apart=())
    driver.facets = types.SimpleNamespace(of=lambda host_id: reading, turn=lambda: None)
    selection.host.choices = {"c3": picked("elsewhere")}
    selection.host.picks_changed.emit("c3")
    assert [asked[0] for asked in native.asked] == [{"L": ""}]
