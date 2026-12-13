"""A panel chart whose choice filters its layer reads it filtered by everything but itself (PR 3, spec § 3 bis)."""
import pytest

from . import test_widgets_driver as support

env = support.env
pytestmark = pytest.mark.unit
ALL = [dict(value="a", count=5, others=False), dict(value="b", count=3, others=False),
       dict(value="c", count=2, others=False)]
ONLY_A = [dict(value="a", count=5, others=False)]
PICK = dict(values=["a"], named=["a", "b", "c"], others=False)


@pytest.fixture
def chart(env):
    """A panel chart on ``type``; the layer is filtered by its choice once ``env.layer.subset`` holds it."""
    row = env.model.make([], "chart", "L", "layer", field="type")
    env.layer.subset = ""
    env.layer.subsetString = lambda: env.layer.subset
    env.adapter.filters_now = lambda widget: bool(widget.get("applied_pick")) and env.layer.subset == "picked"
    env.adapter.chart_bars.side_effect = lambda widget, **_options: list(ONLY_A if env.layer.subset else ALL)
    return row


def shown(host):
    return host.set_bars.call_args.args[1]


def filtered(env, host, row):
    host.rows = [dict(row, applied_pick=PICK)]
    env.layer.subset = "picked"
    env.layer.subsetStringChanged.emit()
    env.driver.refresh_stats()
    return shown(host)


def test_after_filtrer_every_category_stays_and_the_choice_is_drawn_over_them(env, chart):
    host = support.Host("module", [chart], immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert shown(host) == ALL
    assert filtered(env, host, chart) == ALL  # read before the choice filtered the layer
    env.layer.subset = ""  # Undo or Unfilter: the layer as it is, and the choice waits again
    env.layer.subsetStringChanged.emit()
    env.driver.refresh_stats()
    assert shown(host) == ALL


def test_bars_read_while_filtering_are_kept_only_with_the_same_rest_of_the_filter_and_data(env, chart):
    host = support.Host("module", [chart], immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.adapter.other_filters = lambda widget: ('"town" = 1',)  # another condition came in the same pass
    assert filtered(env, host, chart) == ONLY_A
    env.adapter.other_filters = lambda widget: ""
    env.layer.subset = ""
    env.layer.subsetStringChanged.emit()
    env.driver.refresh_stats()
    env.layer.featureAdded.emit()  # its features changed: what was read before says nothing of them now
    assert filtered(env, host, chart) == ONLY_A


def test_bars_that_no_longer_match_what_the_choice_keeps_are_read_again(env, chart):
    host = support.Host("module", [chart], immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.adapter.chart_bars.side_effect = lambda widget, **_options: (
        [dict(value="a", count=4, others=False)] if env.layer.subset else list(ALL))
    assert filtered(env, host, chart) == [dict(value="a", count=4, others=False)]  # changed without a signal
    assert ("module", chart["id"]) not in env.driver._opened


def test_the_dashboard_keeps_reading_its_layer_as_filtered(env, chart):
    host = support.Host("agent", [chart])
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert filtered(env, host, chart) == ONLY_A
