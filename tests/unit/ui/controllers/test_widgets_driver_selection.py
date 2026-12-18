"""Selection subscriptions, feedback provenance and selected caches stay separate from total/range reads."""
import importlib
import types
from unittest.mock import Mock

import pytest

from . import test_widgets_driver as support
from . import test_widgets_driver_picks as picks_support

env = support.env
pytestmark = pytest.mark.unit


class Host(picks_support.Host):
    def __init__(self, name, rows, choices=None):
        super().__init__(name, rows, choices)
        self.set_selection = Mock()
        self.clear_picks = Mock(side_effect=self._clear)

    def _clear(self, layer_id):
        keys = {row['id'] for row in self.rows if row.get('layer_id') == layer_id}
        self.choices = {key: value for key, value in self.choices.items() if key not in keys}


@pytest.fixture
def selected(env, monkeypatch):
    state = {'ids': {11}}
    env.layer.selectionChanged = support.Signal()
    env.layer.selectedFeatureIds = lambda: list(state['ids'])
    env.layer.selectedFeatureCount = lambda: len(state['ids'])
    summary = importlib.import_module(support.PKG + '.adapters.modules.selection_summary')
    read = Mock(side_effect=lambda row, bars=None: dict(value=2, counts=None, limited=False) if row['kind'] == 'stat'
                else dict(value=None, counts=[2], limited=False))
    monkeypatch.setattr(summary, 'read', read)
    stat, chart = support.summary_rows(env)
    rows = [stat, chart]
    env.adapter.chart_bars.return_value = [dict(low=0, high=10, count=4)]
    host = Host('panel', rows)
    writer = importlib.import_module(support.PKG + '.adapters.modules.chart_selection')
    monkeypatch.setattr(writer, 'quote_field', lambda text: '"' + text + '"')
    monkeypatch.setattr(writer, 'quote_value', repr)

    def select(layer, expression):
        state['ids'] = {1, 2} if expression else set()
        layer.selectionChanged.emit([], [], True)
        return True
    write = Mock(side_effect=select)
    monkeypatch.setattr(writer, 'select', write)
    env.driver.add_host(host)
    return types.SimpleNamespace(state=state, read=read, writer=write, host=host, stat=stat, chart=chart)


def test_selection_has_one_subscription_and_disconnects_with_the_last_host(env, selected):
    other = Host('other', selected.host.rows)
    env.driver.add_host(other)
    assert len(env.layer.selectionChanged.slots) == 1
    env.driver.remove_host('panel')
    assert len(env.layer.selectionChanged.slots) == 1
    env.driver.remove_host('other')
    assert env.layer.selectionChanged.slots == []


def test_selected_stats_and_counts_are_shared_without_rereading_total_summaries(env, selected):
    other = Host('other', selected.host.rows)
    env.driver.add_host(other)
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert selected.read.call_count == 2
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 1
    selected.host.set_value.assert_called_with(selected.stat['id'], '2 / 4')
    selected.host.set_selection.assert_any_call(selected.chart['id'], [2], '')
    other.set_value.assert_called_with(selected.stat['id'], '2 / 4')


def test_selection_changes_reread_only_selected_summaries_not_totals_or_range_data(env, selected):
    selected.host.rows.append(env.row)
    env.driver.refresh_stats()
    generations = dict(env.driver._layer_changes)
    totals = dict(env.driver._summary_changes)
    selected.state['ids'] = {12}
    env.layer.selectionChanged.emit([], [], True)
    env.driver.refresh_stats()
    assert selected.read.call_count == 4
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 1
    env.adapter.range_reading.assert_called_once()
    assert env.driver._layer_changes == generations and env.driver._summary_changes == totals


def test_external_selection_clears_choices_without_filtering_saving_or_reselecting(env, selected):
    selected.host.choices = {selected.chart['id']: picks_support.picked('a')}
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == {}
    selected.writer.assert_not_called()
    selected.host.save_widgets.assert_not_called()
    env.driver._selection_timer.start.assert_called_with(150)


def test_own_selection_and_same_id_echo_keep_origin_choices_but_clear_another_host(env, selected):
    chosen = {selected.chart['id']: picks_support.picked('a')}
    selected.host.choices = dict(chosen)
    other = Host('other', selected.host.rows, dict(chosen))
    env.driver.add_host(other)
    selected.host.picks_changed.emit(selected.chart['id'])
    assert selected.host.picks() == chosen and other.picks() == {}
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == chosen
    selected.state['ids'] = {99}
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == {} and other.picks() == {}
    assert selected.writer.call_count == 1


def _filtered(env, subset, given_back=None):
    """The layer takes ``subset``, as QGIS does it: the selection emptied, then the new filter said; Filter may give
    the selection back after."""
    env.layer.subsetString = lambda: subset
    if env.layer.selectedFeatureCount():
        env._ids.clear()
        env.layer.selectionChanged.emit([], [], True)
    env.layer.subsetStringChanged.emit()
    if given_back is not None:
        env._ids.update(given_back)
        env.layer.selectionChanged.emit([], [], True)


@pytest.fixture
def chosen(env, selected):
    """A bar chosen in the chart of the panel: it selected {1, 2} on the layer, unfiltered."""
    picks = {selected.chart['id']: picks_support.picked('a')}
    selected.host.choices = dict(picks)
    selected.host.picks_changed.emit(selected.chart['id'])
    env._ids = selected.state['ids']
    heard = []
    env.driver.user_selected.connect(heard.append)
    return types.SimpleNamespace(picks=picks, heard=heard)


def test_a_choice_stays_when_filter_is_made_from_it(env, selected, chosen):
    """QGIS empties the selection with each new filter, and Filter gives it back: nobody chose, the choice that made
    it stays, its label too (chosen by the user on 18/12/2026); the filter was made from it."""
    _filtered(env, '"type" = 1')
    assert selected.host.picks() == chosen.picks and chosen.heard == [] and not env.driver.went_through('L')
    env._ids.update({1, 2})  # given back
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == chosen.picks and env.driver.went_through('L')
    selected.host.picks_changed.emit(selected.chart['id'])  # the same bars written again, quietly
    assert env.driver.went_through('L')


def test_a_choice_stays_under_a_filter_that_does_not_give_its_selection_back_and_waits(env, selected, chosen):
    _filtered(env, '"type" = 1')
    assert selected.host.picks() == chosen.picks and not env.driver.went_through('L')
    env._ids.add(99)  # then a selection made elsewhere
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == {} and chosen.heard == ['L']


def test_a_selection_emptied_by_hand_takes_the_choice_back_at_once(env, selected, chosen):
    """No new filter: the user deselected, the choice goes, as before."""
    env._ids.clear()
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == {} and chosen.heard == ['L']


@pytest.mark.parametrize("given_back", [True, False])
def test_a_bar_goes_with_its_filter_when_the_layer_is_unfiltered(env, selected, chosen, given_back):
    """Unfilter empties the selection too, given back by Filter or not: a bar clicked in a chart goes with the filter,
    as before; QGIS says nothing when it empties an empty selection."""
    _filtered(env, '"type" = 1', {1, 2} if given_back else None)
    assert selected.host.picks() == chosen.picks
    _filtered(env, '')
    assert selected.host.picks() == {} and not env.driver.went_through('L')


def test_back_to_the_filter_it_was_chosen_under_the_bar_goes_as_with_unfilter(env, selected):
    """Undo takes the layer back to the filter the bar was chosen under: the bar goes with the filter made from it."""
    selected.host.choices = {selected.chart['id']: picks_support.picked('a')}
    env.layer.subsetString = lambda: '"size" > 2'
    selected.host.picks_changed.emit(selected.chart['id'])
    env._ids = selected.state['ids']
    _filtered(env, '"size" > 2 AND "type" = 1', {1, 2})
    assert env.driver.went_through('L')
    _filtered(env, '"size" > 2', {1, 2})  # Undo, the selection given back
    assert selected.host.picks() == {} and not env.driver.went_through('L')


def test_a_new_choice_after_a_filter_waits_again(env, selected, chosen):
    _filtered(env, '"type" = 1', {1, 2})
    assert env.driver.went_through('L')
    selected.host.choices = {}
    selected.host.picks_changed.emit(selected.chart['id'])  # the bar taken back: another selection
    assert not env.driver.went_through('L')


def test_external_change_during_a_selection_write_clears_the_obsolete_choice(env, selected):
    selected.host.choices = {selected.chart['id']: picks_support.picked('a')}

    def nested(layer, expression):
        selected.state['ids'] = {1}
        layer.selectionChanged.emit([], [], True)
        selected.state['ids'] = {99}
        layer.selectionChanged.emit([], [], True)
        return True
    selected.writer.side_effect = nested
    selected.host.picks_changed.emit(selected.chart['id'])
    assert selected.host.picks() == {} and selected.state['ids'] == {99}
    assert selected.writer.call_count == 1


def test_a_large_external_selection_is_detected_by_count_without_enumerating_its_ids(env, selected):
    selected.host.choices = {selected.chart['id']: picks_support.picked('a')}
    selected.host.picks_changed.emit(selected.chart['id'])
    selected.state['ids'] = set(range(1000))
    env.layer.selectedFeatureIds = Mock(side_effect=AssertionError('do not copy a large unrelated selection'))
    env.layer.selectionChanged.emit([], [], True)
    assert selected.host.picks() == {}
    env.layer.selectedFeatureIds.assert_not_called()


def test_the_latest_nested_chart_write_keeps_its_choice(env, selected):
    first = {selected.chart['id']: picks_support.picked('a')}
    second = {selected.chart['id']: picks_support.picked('b')}
    selected.host.choices = dict(first)
    other = Host('other', selected.host.rows, dict(second))
    env.driver.add_host(other)
    entered = []

    def nested(layer, expression):
        entered.append(expression)
        selected.state['ids'] = {len(entered)}
        layer.selectionChanged.emit([], [], True)
        if len(entered) == 1:
            other.choices = dict(second)
            other.picks_changed.emit(selected.chart['id'])
        return True
    selected.writer.side_effect = nested
    selected.host.picks_changed.emit(selected.chart['id'])
    assert selected.host.picks() == {} and other.picks() == second
    assert selected.state['ids'] == {2}


def test_a_write_without_a_changed_signal_still_clears_another_hosts_choices(env, selected):
    chosen = {selected.chart['id']: picks_support.picked('a')}
    selected.host.choices = dict(chosen)
    other = Host('other', selected.host.rows, dict(chosen))
    env.driver.add_host(other)
    selected.writer.side_effect = lambda *_args: True
    selected.host.picks_changed.emit(selected.chart['id'])
    assert selected.host.picks() == chosen and other.picks() == {}


def test_clearing_qgis_selection_restores_plain_totals_and_removes_overlay(env, selected):
    env.driver.refresh_stats()
    selected.state['ids'] = set()
    env.layer.selectionChanged.emit([], [], True)
    selected.read.reset_mock()
    env.driver.refresh_stats()
    selected.host.set_value.assert_called_with(selected.stat['id'], '4')
    selected.host.set_selection.assert_any_call(selected.chart['id'], None, '')
    selected.read.assert_not_called()


def test_limited_selection_keeps_total_and_reports_a_note(env, selected):
    selected.read.side_effect = None
    selected.read.return_value = dict(value=None, counts=None, limited=True)
    env.driver.refresh_stats()
    selected.host.set_value.assert_called_with(selected.stat['id'], '4')
    selected.host.set_selection.assert_any_call(selected.chart['id'], None, 'Selection is too large to display.')


def test_hidden_hosts_are_not_read_and_follow_the_current_selection_when_shown(env, selected):
    selected.host.visible = False
    env.driver.refresh_stats()
    selected.read.assert_not_called()
    selected.state['ids'] = {12}
    env.layer.selectionChanged.emit([], [], True)
    selected.host.visible = True
    env.driver.host_shown('panel')
    env.driver.refresh_stats()
    assert selected.read.call_count == 2


def test_a_signal_during_a_selected_read_never_caches_the_obsolete_result(env, selected):
    selected.host.rows = [selected.stat]
    calls = []

    def read(row, bars=None):
        calls.append(row)
        if len(calls) == 1:
            selected.state['ids'] = {12}
            env.layer.selectionChanged.emit([], [], True)
        return dict(value=len(calls), counts=None, limited=False)
    selected.read.side_effect = read
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert len(calls) == 2
    selected.host.set_value.assert_called_with(selected.stat['id'], '2 / 4')


@pytest.mark.parametrize('origin, expected', [(1, 2), (3, 2), (2, 4), (4, 4)])
def test_selected_virtual_or_joined_fields_are_not_cached_as_local_data(env, selected, origin, expected):
    env.layer.fields = lambda: types.SimpleNamespace(lookupField=lambda name: 0, fieldOrigin=lambda index: origin)
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert selected.read.call_count == expected


def test_data_changes_refresh_both_total_and_selected_values(env, selected):
    env.driver.refresh_stats()
    env.layer.attributeValueChanged.emit(1, 0, 3)
    env.driver.refresh_stats()
    assert selected.read.call_count == 4
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 2


def test_project_reset_forgets_choices_and_selected_cache(env, selected):
    selected.host.choices = {selected.chart['id']: picks_support.picked('a')}
    env.driver.refresh_stats()
    env.project.cleared.emit()
    env.driver.refresh_stats()
    assert selected.host.picks() == {} and selected.read.call_count == 4


def test_missing_selected_reads_are_retried_without_rereading_the_total(env, selected):
    selected.read.side_effect = None
    selected.read.return_value = None
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert selected.read.call_count == 4
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 1


def test_hosts_cannot_modify_each_others_cached_selection_counts(env, selected):
    other = Host('other', selected.host.rows)
    env.driver.add_host(other)

    def mutate(row_id, counts=None, note=''):
        if counts is not None:
            counts[0] = 99
    selected.host.set_selection.side_effect = mutate
    env.driver.refresh_stats()
    other.set_selection.assert_any_call(selected.chart['id'], [2], '')


def test_a_host_removed_during_a_read_is_not_written_through_its_deleted_control(env, selected):
    other = Host('other', selected.host.rows)
    env.driver.add_host(other)

    def remove(row, bars=None):
        env.driver.remove_host('panel')
        return dict(value=2, counts=None, limited=False)
    selected.read.side_effect = remove
    selected.host.set_value.side_effect = AssertionError('the panel control has been destroyed')
    env.driver.refresh_stats()
    selected.host.set_value.assert_not_called()


def test_removed_layers_and_teardown_disconnect_selection_signals(env, selected):
    env.driver.refresh_stats()
    del env.project.layers['L']
    env.project.layersRemoved.emit(['L'])
    assert env.layer.selectionChanged.slots == []
    env.driver.teardown()
    env.driver.teardown()
    assert env.layer.selectionChanged.slots == []
