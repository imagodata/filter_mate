"""A panel chart whose choice filters its layer reads it filtered by everything but itself (PR 3, spec § 3 bis)."""
from unittest.mock import Mock

import pytest

from . import test_widgets_driver as support

env = support.env
pytestmark = pytest.mark.unit
ALL = [dict(value="a", count=5, others=False), dict(value="b", count=3, others=False),
       dict(value="c", count=2, others=False)]
ONLY_A = [dict(value="a", count=5, others=False)]
PICK = dict(values=["a"], named=["a", "b", "c"], others=False)


def parts(subset):
    return [part for part in subset.split(" AND ") if part]


@pytest.fixture
def chart(env):
    """A panel chart on ``type``; its choice is the condition ``picked`` of ``env.layer.subset``."""
    row = env.model.make([], "chart", "L", "layer", field="type")
    env.layer.subset = ""
    env.layer.subsetString = lambda: env.layer.subset
    env.adapter.filters_now = lambda widget: bool(widget.get("applied_pick")) and "picked" in parts(env.layer.subset)
    env.adapter.other_filters = lambda widget, subset=None: tuple(
        part for part in parts(env.layer.subset if subset is None else subset) if part != "picked")
    env.adapter.chart_bars.side_effect = lambda widget, **_options: list(
        ONLY_A if "picked" in parts(env.layer.subset) else ALL)
    return row


def shown(host):
    return host.set_bars.call_args.args[1]


def set_filter(env, subset):
    """A new filter as QGIS sets it: dataChanged with the new filter first, then subsetStringChanged."""
    env.layer.subset = subset
    env.layer.dataChanged.emit()
    env.layer.subsetStringChanged.emit()


def filtered(env, host, row, subset="picked"):
    host.rows = [dict(row, applied_pick=PICK)]
    set_filter(env, subset)
    env.driver.refresh_stats()
    return shown(host)


def opened(env, chart):
    host = support.Host("module", [chart], immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    return host


def test_after_filtrer_every_category_stays_and_the_choice_is_drawn_over_them(env, chart):
    host = opened(env, chart)
    assert shown(host) == ALL
    assert filtered(env, host, chart) == ALL  # read before the choice filtered the layer
    set_filter(env, "")  # Undo or Unfilter: the layer as it is, and the choice waits again
    env.driver.refresh_stats()
    assert shown(host) == ALL


def test_bars_read_while_filtering_are_kept_only_with_the_same_rest_of_the_filter_and_data(env, chart):
    host = opened(env, chart)
    assert filtered(env, host, chart, '"town" = 1 AND picked') == ONLY_A  # another condition came in the same pass
    set_filter(env, "")
    env.driver.refresh_stats()
    env.layer.featureAdded.emit()  # its features changed: what was read before says nothing of them now
    assert filtered(env, host, chart) == ONLY_A


@pytest.mark.parametrize("signal", ["dataChanged", "updatedFields"])
def test_bars_read_before_a_reload_or_new_fields_are_read_again(env, chart, signal):
    """Review 13: the data or the fields changed with the filter as it was (a reload, a field renamed)."""
    host = opened(env, chart)
    getattr(env.layer, signal).emit()
    assert filtered(env, host, chart) == ONLY_A


def test_bars_that_no_longer_match_what_the_choice_keeps_are_read_again(env, chart):
    host = opened(env, chart)
    env.adapter.chart_bars.side_effect = lambda widget, **_options: (
        [dict(value="a", count=4, others=False)] if env.layer.subset else list(ALL))
    assert filtered(env, host, chart) == [dict(value="a", count=4, others=False)]  # changed without a signal
    assert ("module", chart["id"]) not in env.driver._opened


def test_a_choice_applied_that_does_not_filter_yet_keeps_its_bars_for_when_it_does(env, chart):
    """A project opened again, its choice not held by the layer: what is read until then is read with all but it."""
    host = opened(env, dict(chart, applied_pick=PICK))
    assert shown(host) == ALL
    assert filtered(env, host, chart) == ALL


def test_a_chart_without_a_choice_applied_reads_no_filter(env, chart):
    """Review 12: neither ``filters_now`` nor ``other_filters`` at each refresh of a chart that applies nothing."""
    env.adapter.filters_now = Mock(side_effect=AssertionError("filters_now"))
    env.adapter.other_filters = Mock(side_effect=AssertionError("other_filters"))
    host = opened(env, chart)
    env.driver.refresh_stats()
    assert shown(host) == ALL


def test_the_rest_of_the_filter_its_bars_were_read_with_is_worked_out_once_for_a_choice(env, chart):
    other_filters = env.adapter.other_filters
    read = []
    env.adapter.other_filters = lambda widget, subset=None: read.append(subset) or other_filters(widget, subset)
    host = opened(env, chart)
    assert filtered(env, host, chart) == ALL
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert shown(host) == ALL and read.count("") == 1  # the filter the bars were read with: once


def test_the_dashboard_keeps_reading_its_layer_as_filtered(env, chart):
    host = support.Host("agent", [chart])
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert filtered(env, host, chart) == ONLY_A
