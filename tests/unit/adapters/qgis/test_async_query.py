"""Cancellation and generation guards independent of a running QGIS application."""
import builtins
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

PATH = Path(__file__).resolve().parents[4] / 'adapters/qgis/async_query.py'


@pytest.fixture
def module(monkeypatch):
    import sys
    import types
    core = types.ModuleType('qgis.core')
    core.QgsTask = None
    core.QgsFeedback = None
    core.QgsVectorLayerFeatureSource = None
    core.QgsExpression = MagicMock()
    core.QgsApplication = MagicMock()
    core.QgsFeatureRequest = lambda request: request  # the copy a task reads
    monkeypatch.setitem(sys.modules, 'qgis.core', core)

    class Task:
        class Flag:
            CanCancel = 1

        def __init__(self, *args):
            self.cancelled = False
            self.taskCompleted = MagicMock()
            self.taskTerminated = MagicMock()

        def setDependentLayers(self, layers):
            pass

        def cancel(self):
            self.cancelled = True

        def isCanceled(self):
            return self.cancelled

        def description(self):
            return 'read'

    monkeypatch.setattr(core, 'QgsTask', Task)
    monkeypatch.setattr(core, 'QgsFeedback', MagicMock(side_effect=lambda: MagicMock()))
    monkeypatch.setattr(core, 'QgsVectorLayerFeatureSource', MagicMock(side_effect=lambda layer: MagicMock()))
    spec = importlib.util.spec_from_file_location('filter_mate.adapters.qgis.async_query', PATH)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    loaded.WATCHERS = []

    class Watcher:  # the QObject receiver of a read, without Qt
        def __init__(self, callback):
            self.changed = callback
            self.deleteLater = MagicMock()
            loaded.WATCHERS.append(self)

    monkeypatch.setattr(loaded, '_watcher', Watcher)
    probe = types.ModuleType('probe')
    probe.is_remote_layer = lambda _layer: True
    monkeypatch.setitem(sys.modules, 'filter_mate.adapters.qgis.source_capability_probe', probe)
    validation = types.ModuleType('validation')
    validation.is_sip_deleted = lambda _layer: False
    monkeypatch.setitem(sys.modules, 'filter_mate.infrastructure.utils.validation_utils', validation)
    name = 'filter_mate.infrastructure.utils.layer_reading'  # for a layer with calculated fields
    spec = importlib.util.spec_from_file_location(name, PATH.parents[2] / 'infrastructure/utils/layer_reading.py')
    monkeypatch.setitem(sys.modules, name, importlib.util.module_from_spec(spec))
    spec.loader.exec_module(sys.modules[name])
    return loaded


def test_no_read_during_construction(module):
    compute, deliver = MagicMock(), MagicMock()
    task = module.SnapshotQueryTask('read', MagicMock(), compute, deliver)
    compute.assert_not_called()
    deliver.assert_not_called()
    assert task.run()
    deliver.assert_not_called()
    task.finished(True)
    deliver.assert_called_once_with(compute.return_value)


def test_cancel_uses_feedback_and_drops_completed_result(module):
    callback = MagicMock()
    task = module.SnapshotQueryTask('read', MagicMock(), lambda _: [1], callback)
    assert task.run()
    task.cancel()
    task.feedback.cancel.assert_called_once()
    task.finished(True)
    callback.assert_not_called()


def test_generation_drops_result_from_previous_expression(module):
    slot = module.QuerySlot()
    first = MagicMock()
    generation = slot.replace(first)
    assert slot.accepts(generation)
    second_generation = slot.replace(MagicMock())
    first.cancel.assert_called_once()
    assert not slot.accepts(generation)
    assert slot.accepts(second_generation)
    slot.cancel()
    assert not slot.accepts(second_generation)


def test_cancel_before_start_never_reads(module):
    compute = MagicMock()
    task = module.SnapshotQueryTask('read', MagicMock(), compute, MagicMock())
    task.cancel()
    assert not task.run()
    compute.assert_not_called()


def test_error_never_delivers_partial_result(module):
    callback = MagicMock()

    def fail(task):
        raise ValueError('read failed')

    task = module.SnapshotQueryTask('read', MagicMock(), fail, callback)
    assert not task.run()
    task.finished(False)
    callback.assert_not_called()
    assert isinstance(task.error, ValueError)


def test_iterator_is_closed_on_cancellation(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    iterator = MagicMock()
    iterator.__iter__.return_value = iter([1, 2])
    task.source.getFeatures.return_value = iterator
    request = MagicMock()
    features = task.features(request)
    assert next(features) == 1
    task.cancel()
    assert list(features) == []
    iterator.close.assert_called_once()
    request.setFeedback.assert_called_once_with(task.feedback)


def _owner_layer():
    from types import SimpleNamespace
    layer = MagicMock()
    layer.id.return_value = 'layer'
    layer.source.return_value = 'source'
    layer.subsetString.return_value = ''
    return SimpleNamespace(), layer


def test_submit_drops_changed_subset_at_delivery(module):
    owner, layer = _owner_layer()
    callback = MagicMock()
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], callback)
    assert task.run()
    layer.subsetString.return_value = 'changed'
    task.finished(True)
    callback.assert_not_called()


def test_replaced_query_cannot_deliver_after_its_run_completed(module):
    owner, layer = _owner_layer()
    old_callback = MagicMock()
    old = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], old_callback)
    assert old.run()
    new_callback = MagicMock()
    new = module.submit_query(owner, 'query', layer, 'read', lambda _: [2], new_callback)
    old.finished(True)
    old_callback.assert_not_called()
    assert new.run()
    new.finished(True)
    new_callback.assert_called_once_with([2])


SIGNALS = ('willBeDeleted', 'subsetStringChanged', 'dataChanged', 'geometryChanged', 'updatedFields', 'crsChanged',
           'dataSourceChanged')


def test_layer_deleted_signal_cancels_feedback(module):
    owner, layer = _owner_layer()
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock())
    invalidate = layer.willBeDeleted.connect.call_args.args[0]
    invalidate()
    assert task.isCanceled()
    task.feedback.cancel.assert_called_once()


def test_every_signal_of_every_layer_goes_to_the_receiver_of_the_read(module):
    owner, layer = _owner_layer()
    other = MagicMock()
    module.submit_query(owner, 'query', layer, 'union', lambda _: None, MagicMock(), dependencies=[layer, other])
    watcher, = module.WATCHERS
    for dependent in (layer, other):
        for name in SIGNALS:
            getattr(dependent, name).connect.assert_called_once_with(watcher.changed)


def test_no_signal_of_a_layer_is_ever_disconnected_the_receiver_goes_instead(module):
    """A layer QGIS loaded is not followed by sip: disconnecting one deleted meanwhile crashed QGIS 4.2 twice."""
    owner, layer = _owner_layer()
    other = MagicMock()
    task = module.submit_query(owner, 'query', layer, 'union', lambda _: None, MagicMock(), dependencies=[layer, other])
    watcher, = module.WATCHERS
    settled = task.on_settled
    settled()
    settled()  # a second call lets go of nothing more
    watcher.deleteLater.assert_called_once()
    for dependent in (layer, other):
        for name in SIGNALS:
            getattr(dependent, name).disconnect.assert_not_called()


def test_a_signal_after_the_read_settled_cancels_nothing(module):
    owner, layer = _owner_layer()
    loading = MagicMock()
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    watcher, = module.WATCHERS
    task.finished(True)
    generation = owner.query.generation
    watcher.changed()  # queued before the receiver is deleted
    assert owner.query.generation == generation and not task.isCanceled()


def test_cancel_resets_loading_state(module):
    owner, layer = _owner_layer()
    loading = MagicMock()
    module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    loading.assert_called_once_with(True)
    owner.query.cancel()
    assert loading.call_args.args == (False,)


def test_previous_termination_does_not_clear_new_loading_state(module):
    owner, layer = _owner_layer()
    loading = MagicMock()
    old = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    module.submit_query(owner, 'query', layer, 'read', lambda _: [2], MagicMock(), loading)
    loading.reset_mock()
    old.finished(False)
    loading.assert_not_called()


def test_the_read_settles_from_finished_never_from_a_signal_of_the_task(module):
    """QGIS 4.2.2 on Windows died entering a function connected to taskTerminated (2026-11-11, three times)."""
    owner, layer = _owner_layer()
    order = []
    loading = MagicMock(side_effect=lambda on: order.append(('loading', on)))
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1],
                               lambda result: order.append(('deliver', result)), loading)
    task.taskCompleted.connect.assert_not_called()
    task.taskTerminated.connect.assert_not_called()
    task.result = [1]
    task.finished(True)
    assert order == [('loading', True), ('deliver', [1]), ('loading', False)]
    assert task.on_settled is None and owner.query.task is None
    module.WATCHERS[0].deleteLater.assert_called_once()


def test_a_terminated_read_settles_too_and_a_failing_settlement_stays_inside_finished(module):
    owner, layer = _owner_layer()
    loading = MagicMock()
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    task.cancel()
    task.finished(False)
    assert loading.call_args.args == (False,) and owner.query.task is None
    other = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    other.on_settled = MagicMock(side_effect=RuntimeError('wrapped C/C++ object has been deleted'))
    other.finished(False)  # logged, not raised into QGIS
    assert other.on_settled is None


def _cancel_while_queued(module, monkeypatch):
    """QgsTask::cancel() of a task still queued, as in QGIS 3.22 to master.

    terminated() invokes processSubTasksForTermination on the calling (main)
    thread, so the task manager calls finished(false) before cancel() returns.
    """
    def cancel(self):
        if not self.cancelled:
            self.cancelled = True
            self.finished(False)
    monkeypatch.setattr(module.QgsTask, 'cancel', cancel)


def test_a_follower_of_a_read_is_called_from_finished_after_the_read_settled(module):
    """#349 for the code that waits for a read (Filter or Identify clicked while the selection loads)."""
    owner, layer = _owner_layer()
    order = []
    loading = MagicMock(side_effect=lambda on: order.append(('loading', on)))
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    task.when_settled(lambda: order.append('follower'))
    task.finished(True)
    assert order == [('loading', True), ('loading', False), 'follower']
    task.taskCompleted.connect.assert_not_called()
    task.taskTerminated.connect.assert_not_called()


@pytest.mark.parametrize('end', ['completed', 'failed', 'cancelled running', 'cancelled queued', 'replaced'])
def test_a_follower_is_called_exactly_once_however_the_read_ends(module, monkeypatch, end):
    owner, layer = _owner_layer()
    if end in ('cancelled queued', 'replaced'):
        _cancel_while_queued(module, monkeypatch)

    def compute(task):
        if end == 'failed':
            raise ValueError('read failed')
        return [1]

    task = module.submit_query(owner, 'query', layer, 'read', compute, MagicMock())
    follower = MagicMock()
    task.when_settled(follower)
    if end in ('completed', 'failed'):
        task.finished(task.run())
    elif end == 'cancelled running':
        task.cancel()
        task.finished(task.run())
    elif end == 'cancelled queued':
        owner.query.cancel()
    else:
        new = module.submit_query(owner, 'query', layer, 'read', compute, MagicMock())
        follower.assert_called_once_with()
        new.finished(new.run())
    follower.assert_called_once_with()
    task.finished(False)  # a second termination (a race in QGIS) follows nothing more
    follower.assert_called_once_with()


def test_a_failing_follower_neither_stops_the_others_nor_escapes_finished(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    first = MagicMock(side_effect=RuntimeError('wrapped C/C++ object has been deleted'))
    second = MagicMock()
    task.when_settled(first)
    task.when_settled(second)
    task.finished(False)  # logged, not raised into QGIS
    first.assert_called_once_with()
    second.assert_called_once_with()


def test_a_follower_of_a_read_already_settled_is_called_at_once(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.finished(True)
    follower = MagicMock()
    task.when_settled(follower)
    follower.assert_called_once_with()
    task.finished(True)
    follower.assert_called_once_with()


def test_a_read_the_task_manager_never_took_settles_at_once(module):
    """addTask raised: finished() would never come, the slot would keep the task and its loading lease."""
    import sys
    owner, layer = _owner_layer()
    loading = MagicMock()
    add = sys.modules['qgis.core'].QgsApplication.taskManager.return_value.addTask
    add.side_effect = RuntimeError('wrapped C/C++ object of type QgsTaskManager has been deleted')
    with pytest.raises(RuntimeError):
        module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    task = add.call_args.args[0]
    assert owner.query.task is None and owner.query.loading is None
    assert [call.args for call in loading.call_args_list] == [(True,), (False,)]
    module.WATCHERS[0].deleteLater.assert_called_once()
    follower = MagicMock()
    task.when_settled(follower)
    follower.assert_called_once_with()
    add.side_effect = None
    module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    assert loading.call_args.args == (True,)  # the next read takes the lease again


def test_a_settled_read_holds_its_followers_no_longer(module):
    import gc
    import weakref

    class Dock:
        followed = False

        def follow(self):
            self.followed = True

    dock = Dock()
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.when_settled(dock.follow)
    task.finished(True)
    assert dock.followed
    gone = weakref.ref(dock)
    del dock
    gc.collect()
    assert gone() is None


def test_iterator_closes_when_consumer_stops_after_first_row(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    iterator = MagicMock()
    iterator.__iter__.return_value = iter([1, 2])
    task.source.getFeatures.return_value = iterator
    features = task.features(MagicMock())
    assert next(features) == 1
    features.close()
    iterator.close.assert_called_once()


@pytest.mark.parametrize('functions,variables,safe', [
    ({'lower', 'coalesce'}, set(), True),
    ({'aggregate'}, set(), False),
    ({'get_feature'}, set(), False),
    ({'eval'}, set(), False),
    (set(), {'layer'}, False),
])
def test_remote_expression_never_dereferences_live_layers(module, monkeypatch, functions, variables, safe):
    _expression(monkeypatch, module, functions=functions, variables=variables)
    assert module.remote_expression_is_safe('expression') is safe


@pytest.mark.parametrize('signal_name', ['dataChanged', 'crsChanged', 'updatedFields', 'dataSourceChanged'])
def test_secondary_layer_data_change_cancels_union_query(module, signal_name):
    owner, first = _owner_layer()
    second = MagicMock()
    task = module.submit_query(owner, 'query', first, 'union', lambda _: None, MagicMock(),
                               dependencies=[first, second])
    getattr(second, signal_name).connect.call_args.args[0]()
    assert task.isCanceled()


def test_already_cancelled_read_does_not_open_an_iterator(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.cancel()
    assert list(task.features(MagicMock())) == []
    task.source.getFeatures.assert_not_called()


def test_request_uses_a_bounded_provider_timeout(module):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.source.getFeatures.return_value.__iter__.return_value = iter([])
    request = MagicMock()
    assert list(task.features(request)) == []
    request.setTimeout.assert_called_once_with(30000)


def test_slow_eof_is_an_error_instead_of_a_partial_success(module, monkeypatch):
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.source.getFeatures.return_value.__iter__.return_value = iter([])
    from types import SimpleNamespace
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=MagicMock(side_effect=[0, 30])))
    with pytest.raises(TimeoutError):
        list(task.features(MagicMock()))
    task.source.getFeatures.return_value.close.assert_called_once()


def test_repeated_values_stop_at_scan_budget_and_report_partial(module):
    task = MagicMock()
    seen = []

    def features(request):
        for i in range(100000):
            seen.append(i)
            yield {0: 'same'}

    task.features.side_effect = features
    request = MagicMock()
    values, partial = module.collect_unique_values(task, request, 0, 10, scan_limit=100)
    assert values == ['same']
    assert partial
    assert len(seen) == 101
    request.setLimit.assert_called_once_with(101)


def test_complete_unique_values_do_not_report_a_partial_result(module):
    task = MagicMock()
    task.features.return_value = iter([{0: 'b'}, {0: 'a'}, {0: 'a'}])
    assert module.collect_unique_values(task, MagicMock(), 0, 10) == (['a', 'b'], False)


def _with_total(sources):
    """A layer whose field « total » is calculated; ``sources``: those made of it."""
    layer = MagicMock()
    layer.fields.return_value.__len__.return_value = 1
    layer.fields.return_value.at.return_value.name.return_value = 'total'
    layer.expressionField.return_value = "aggregate('towns', 'sum', \"pop\")"

    def make(_layer):
        sources.append(MagicMock())
        sources[-1].getFeatures.return_value.__iter__.return_value = iter([1])
        return sources[-1]
    return layer, make


def test_a_field_joined_by_a_calculated_one_is_calculated_too(module, monkeypatch):
    """2026-12-29: to read it QGIS evaluates the field the join goes by: read twice from one source, QGIS 4.4 crashes."""
    sources = []
    layer, make = _with_total(sources)
    names, fields = ['kind', 'total', 'names_label'], layer.fields.return_value
    fields.__len__.return_value = 3
    fields.at.side_effect = lambda index: MagicMock(**{'name.return_value': names[index]})
    fields.names.return_value = names
    layer.expressionField.side_effect = lambda index: "'a' || 1" if names[index] == 'total' else ''
    layer.dataProvider.return_value.fields.return_value.names.return_value = ['kind']
    layer.vectorJoins.return_value = [MagicMock(**{'targetFieldName.return_value': 'kind'})]
    assert module.calculated_fields(layer) == {'total'}
    layer.vectorJoins.return_value.append(MagicMock(**{'targetFieldName.return_value': 'total'}))
    monkeypatch.setattr(module, 'unsafe_virtual_fields', lambda layer: set())
    monkeypatch.setattr(module, 'request_reads_fields', lambda request, names, fields: request in names)
    source = module.task_source(layer, make)
    (first, calculated), (second, _) = source.one('names_label'), source.one('names_label')
    assert calculated and first is not second
    assert source.one('kind') == (sources[0], False) == source.one('kind')


@pytest.mark.parametrize('success', [True, False])
def test_a_task_that_ends_lets_go_of_the_layer(module, monkeypatch, success):
    """As one given up: no more source is made of it."""
    layer, make = _with_total([])
    monkeypatch.setattr(module, 'QgsVectorLayerFeatureSource', make)
    monkeypatch.setattr(module, 'unsafe_virtual_fields', lambda layer: set())
    task = module.SnapshotQueryTask('read', layer, lambda task: None, MagicMock())
    assert task.source._held == [layer]
    task.finished(success)
    assert task.source._held == []


def test_virtual_project_expression_is_rejected_before_worker_reads(module, monkeypatch):
    sources = []
    layer, make = _with_total(sources)
    monkeypatch.setattr(module, 'QgsVectorLayerFeatureSource', make)
    monkeypatch.setattr(module, 'unsafe_virtual_fields', lambda layer: {'total'})
    monkeypatch.setattr(module, 'request_reads_fields', lambda request, names, fields: 'total' in names)
    task = module.SnapshotQueryTask('read', layer, lambda task: list(task.features(MagicMock())), MagicMock())
    assert not task.run()
    assert isinstance(task.error, module.UnsafeVirtualFieldError)
    assert sources and not any(source.getFeatures.called for source in sources)


def test_a_request_without_the_unsafe_virtual_field_is_read(module, monkeypatch):
    # A zoom (setNoAttributes) does not evaluate the virtual field: it is no reason to refuse it.
    layer, make = _with_total([])
    monkeypatch.setattr(module, 'QgsVectorLayerFeatureSource', make)
    monkeypatch.setattr(module, 'unsafe_virtual_fields', lambda layer: {'total'})
    monkeypatch.setattr(module, 'request_reads_fields', lambda request, names, fields: False)
    task = module.SnapshotQueryTask('read', layer, lambda task: list(task.features(MagicMock())), MagicMock())
    assert task.run()
    assert task.result == [1]


class _Request:
    """A QgsFeatureRequest stand-in for the attribute rules of request_reads_fields."""

    SUBSET = 2

    def __init__(self, subset=None, expression_columns=(), order_columns=()):
        self.subset = subset
        self.expression_columns = expression_columns
        self.order_columns = order_columns

    def flags(self):
        return self.SUBSET if self.subset is not None else 0

    def subsetOfAttributes(self):
        return list(self.subset or [])

    def filterExpression(self):
        if not self.expression_columns:
            return None
        return MagicMock(referencedColumns=MagicMock(return_value=set(self.expression_columns)))

    def orderBy(self):
        return MagicMock(usedAttributes=MagicMock(return_value=set(self.order_columns)))


@pytest.mark.parametrize('request_, reads', [
    (_Request(), True),                                    # all attributes
    (_Request(subset=[]), False),                          # setNoAttributes()
    (_Request(subset=[3]), True),                          # the field itself
    (_Request(subset=[0]), False),                         # another field
    (_Request(subset=[], expression_columns={'total'}), True),
    (_Request(subset=[], expression_columns={'#!allattributes!#'}), True),
    (_Request(subset=[], order_columns={'total'}), True),
    (_Request(subset=[0], expression_columns={'name'}), False),
    (_Request(subset=[], expression_columns={'TOTAL'}), True),   # "TOTAL" resolves to total
    (_Request(subset=[], expression_columns={'Amount'}), True),  # so does its alias
])
def test_only_a_request_that_evaluates_the_field_reads_it(module, request_, reads):
    import sys
    sys.modules['qgis.core'].QgsFeatureRequest = MagicMock()
    sys.modules['qgis.core'].QgsFeatureRequest.Flag.SubsetOfAttributes = _Request.SUBSET
    fields = MagicMock()
    # QgsFields.lookupField: exact name, then case-insensitive, then the alias ("Amount" is total's).
    fields.lookupField.side_effect = lambda name: {'name': 0, 'total': 3, 'amount': 3}.get(name.lower(), -1)
    assert module.request_reads_fields(request_, {'total'}, fields) is reads


def _expression(monkeypatch, module, functions=(), variables=(), columns=(), parser_error=False):
    import sys
    expression = MagicMock()
    expression.hasParserError.return_value = parser_error
    expression.referencedFunctions.return_value = set(functions)
    expression.referencedVariables.return_value = set(variables)
    expression.referencedColumns.return_value = set(columns)
    monkeypatch.setattr(sys.modules['qgis.core'], 'QgsExpression', MagicMock(return_value=expression))


@pytest.mark.parametrize('functions', [
    {'now'}, {'left'}, {'right'}, {'strpos'}, {'format_date'}, {'array_contains', 'string_to_array'},
    {'to_date', 'age', 'year'}, {'regexp_matches'}, {'map_get', 'from_json'}, {'make_valid', 'buffer'},
])
def test_common_pure_functions_run_in_a_worker(module, monkeypatch, functions):
    _expression(monkeypatch, module, functions=functions)
    assert module.expression_refusal('expression') is None


@pytest.mark.parametrize('functions', [
    {'aggregate'}, {'get_feature'}, {'represent_value'}, {'overlay_intersects'}, {'eval'},
    {'layer_property'}, {'is_selected'}, {'ramp_color'}, {'sqlite_fetch_and_increment'}, {'my_python_function'},
    {'file_name'}, {'file_path'}, {'base_file_name'}, {'file_suffix'},   # a text may name a project layer (3.30+)
])
def test_functions_reaching_layers_or_the_project_are_refused(module, monkeypatch, functions):
    _expression(monkeypatch, module, functions=functions)
    assert module.expression_refusal('expression') == module.UNSAFE


def test_a_syntax_error_is_not_reported_as_an_unsafe_expression(module, monkeypatch):
    _expression(monkeypatch, module, parser_error=True)
    assert module.expression_refusal('"name" = ') == module.SYNTAX
    fields = MagicMock()
    fields.indexOf.return_value = -1
    fields.lookupField.return_value = -1
    _expression(monkeypatch, module, columns={'nmae'})
    assert module.expression_refusal('"nmae" = 1', fields) == module.SYNTAX


def test_refusal_messages_name_what_is_refused(module, monkeypatch):
    import sys
    import types
    qtcore = types.ModuleType('qgis.PyQt.QtCore')
    qtcore.QCoreApplication = MagicMock()
    qtcore.QCoreApplication.translate.side_effect = lambda context, text: text
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', qtcore)
    assert 'virtual field' in module.refusal_message(module.VIRTUAL_FIELD)
    assert 'syntax' in module.refusal_message(module.SYNTAX)
    assert 'expression' in module.refusal_message(module.UNSAFE)


def test_a_virtual_field_using_an_unsafe_one_is_unsafe_too(module, monkeypatch):
    import sys

    def parse(text):
        expression = MagicMock()
        expression.hasParserError.return_value = False
        expression.referencedVariables.return_value = set()
        unsafe = 'aggregate' in text
        expression.referencedFunctions.return_value = {'aggregate'} if unsafe else set()
        expression.referencedColumns.return_value = set() if unsafe else {'total'}
        return expression

    monkeypatch.setattr(sys.modules['qgis.core'], 'QgsExpression', MagicMock(side_effect=parse))
    layer = MagicMock()
    names = ['id', 'total', 'share']
    layer.fields.return_value.__len__.return_value = 3
    layer.fields.return_value.at.side_effect = lambda index: MagicMock(name=names[index], **{'name.return_value': names[index]})
    layer.fields.return_value.indexOf.return_value = -1
    layer.fields.return_value.lookupField.return_value = 1
    layer.expressionField.side_effect = lambda index: {1: "aggregate('x', 'sum', v)", 2: '"total" / 2'}.get(index, '')
    assert module.unsafe_virtual_fields(layer) == {'total', 'share'}


def test_reads_never_prompt_on_exit_nor_crowd_the_task_bar(module, monkeypatch):
    import sys
    flags = sys.modules['qgis.core'].QgsTask.Flag
    monkeypatch.setattr(flags, 'CancelWithoutPrompt', 4, raising=False)
    monkeypatch.setattr(flags, 'Hidden', 8, raising=False)
    assert module._task_flags() == flags.CanCancel | 4 | 8


def test_task_flags_on_a_qgis_without_hidden_tasks(module, monkeypatch):
    import sys
    flags = sys.modules['qgis.core'].QgsTask.Flag
    assert not hasattr(flags, 'Hidden')
    assert module._task_flags() == flags.CanCancel


def test_delivery_error_is_recorded_without_escaping_the_qgis_callback(module):
    task = module.SnapshotQueryTask('read', MagicMock(), lambda _: [1], MagicMock(side_effect=ValueError('bad view')))
    assert task.run()
    task.finished(True)
    assert isinstance(task.error, ValueError)
    assert task.deliver is None and task.compute is None


def test_replacing_a_pending_read_keeps_the_loading_lease(module):
    owner, layer = _owner_layer()
    loading = MagicMock()
    module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock(), loading)
    module.submit_query(owner, 'query', layer, 'read', lambda _: [2], MagicMock(), loading)
    loading.assert_called_once_with(True)
    owner.query.cancel()
    assert [call.args[0] for call in loading.call_args_list] == [True, False]


def test_clearing_an_expression_cancels_a_completed_but_undelivered_read(module):
    import ast
    from types import MethodType
    owner, layer = _owner_layer()
    callback = MagicMock()
    task = module.submit_query(owner, '_selection_query', layer, 'old', lambda _: [1], callback)
    assert task.run()
    controller = PATH.parents[2] / 'ui/controllers/exploring_controller.py'
    tree = ast.parse(controller.read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'ExploringController')
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == '_empty_remote_selection')
    namespace = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(controller), 'exec'), namespace)
    empty = MethodType(namespace['_empty_remote_selection'], owner)
    assert empty('name') == ([], 'name')
    task.finished(True)
    callback.assert_not_called()
    task.feedback.cancel.assert_called_once()


def test_a_slow_successful_match_is_not_a_false_timeout(module, monkeypatch):
    from types import SimpleNamespace
    task = module.SnapshotQueryTask('read', MagicMock(), MagicMock(), MagicMock())
    task.source.getFeatures.return_value.__iter__.return_value = iter([1])
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=MagicMock(side_effect=[0, 45, 45.1])))
    assert list(task.features(MagicMock())) == [1]
    task.source.getFeatures.return_value.close.assert_called_once()


def test_wfs_expression_allows_time_for_client_side_page_scans(module):
    layer = MagicMock()
    layer.providerType.return_value = 'WFS'
    task = module.SnapshotQueryTask('read', layer, MagicMock(), MagicMock())
    task.source.getFeatures.return_value.__iter__.return_value = iter([])
    request = MagicMock()
    assert list(task.features(request)) == []
    request.setTimeout.assert_called_once_with(120000)


def test_a_read_on_the_gui_thread_never_raises_into_its_slot(module, monkeypatch):
    import sys
    import types
    qtcore = types.ModuleType('qgis.PyQt.QtCore')
    qtcore.QCoreApplication = MagicMock()
    qtcore.QCoreApplication.translate.side_effect = lambda context, text: text
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', qtcore)
    feedback = types.ModuleType('feedback')
    feedback.show_warning = MagicMock()
    monkeypatch.setattr(module, '__package__', 'filter_mate.adapters.qgis', raising=False)
    monkeypatch.setitem(sys.modules, 'filter_mate.infrastructure.feedback', feedback)
    layer = MagicMock()
    layer.getFeatures.side_effect = RuntimeError('connection lost')
    assert module.read_now(layer, lambda task: list(task.features(MagicMock()))) == (False, None)
    assert feedback.show_warning.call_args.args == ('The service could not be read. Please retry.', 'Read failed')
    layer.getFeatures.side_effect = None
    layer.getFeatures.return_value = [1, 2]
    assert module.read_now(layer, lambda task: list(task.features(MagicMock()))) == (True, [1, 2])


class _Scope:
    def __init__(self, variables=None):
        self.variables = dict(variables or {})

    def setVariable(self, name, value):
        self.variables[name] = value


class _Context:
    """A QgsExpressionContext over scopes (the last one wins), as QGIS reads a variable."""

    def __init__(self, scopes=()):
        self.scopes = list(scopes)

    def appendScope(self, scope):
        self.scopes.append(scope)

    def _merged(self):
        merged = {}
        for scope in self.scopes:
            merged.update(scope.variables)
        return merged

    def hasVariable(self, name):
        return name in self._merged()

    def variable(self, name):
        return self._merged().get(name)


def _layer_scopes(monkeypatch, module, **variables):
    import sys
    from types import SimpleNamespace
    core = sys.modules['qgis.core']
    monkeypatch.setattr(core, 'QgsExpressionContextScope', _Scope, raising=False)
    monkeypatch.setattr(core, 'QgsExpressionContext', _Context, raising=False)
    monkeypatch.setattr(core, 'QgsExpressionContextUtils', SimpleNamespace(
        globalProjectLayerScopes=lambda layer: [_Scope(variables)]), raising=False)


def test_a_worker_context_holds_the_variables_and_measure_settings_as_values(module, monkeypatch):
    """2026-11-13: $area kept nothing in the worker on a layer in degrees (planar measure), "pop" > @seuil too."""
    crs, transform_context, live_layer = object(), object(), object()
    _layer_scopes(monkeypatch, module, seuil='5', project_ellipsoid='EPSG:7019', _layer_crs=crs,
                  _project_transform_context=transform_context, project_distance_units='meters',
                  project_area_units='hectares', layer=live_layer, project_title='Routes')
    _expression(monkeypatch, module, functions={'$area'}, variables={'seuil'})
    context = module.worker_expression_context(MagicMock(), '$area > 50 AND "pop" > @seuil')
    assert context is not None and len(context.scopes) == 1
    assert context.scopes[0].variables == {
        'seuil': '5', 'project_ellipsoid': 'EPSG:7019', '_layer_crs': crs, '_project_transform_context':
        transform_context, 'project_distance_units': 'meters', 'project_area_units': 'hectares'}
    assert live_layer not in context.scopes[0].variables.values()  # never a layer or project object


@pytest.mark.parametrize('functions,variables', [
    ({'is_selected'}, set()),
    ({'mean'}, set()),
    ({'aggregate'}, set()),
    ({'var'}, set()),
    (set(), {'layer'}),  # an object, not a value
])
def test_no_worker_context_for_what_reads_the_layer(module, monkeypatch, functions, variables):
    _layer_scopes(monkeypatch, module, layer=object(), seuil='5')
    _expression(monkeypatch, module, functions=functions, variables=variables)
    assert module.worker_expression_context(MagicMock(), 'expression') is None


def test_an_unknown_variable_is_null_in_the_worker_as_on_the_main_thread(module, monkeypatch):
    _layer_scopes(monkeypatch, module)
    _expression(monkeypatch, module, variables={'inconnue'})
    context = module.worker_expression_context(MagicMock(), '"pop" > @inconnue')
    assert context.scopes[0].variables == {'inconnue': None}


@pytest.mark.parametrize('remote, said', [(True, 'The service could not be read. Please retry.'), (False, 'trees')])
def test_a_file_that_was_not_read_is_named_and_is_no_service(module, monkeypatch, remote, said):
    """2026-12-28: the panels read their long layers here, local or not."""
    import sys
    import types
    qtcore, feedback, probe = (types.ModuleType(name) for name in ('qgis.PyQt.QtCore', 'feedback', 'probe'))
    qtcore.QCoreApplication = MagicMock()
    qtcore.QCoreApplication.translate.side_effect = lambda context, text: text
    feedback.show_warning, probe.is_remote_layer = MagicMock(), MagicMock(return_value=remote)
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', qtcore)
    monkeypatch.setattr(module, '__package__', 'filter_mate.adapters.qgis', raising=False)
    monkeypatch.setitem(sys.modules, 'filter_mate.infrastructure.feedback', feedback)
    monkeypatch.setitem(sys.modules, 'filter_mate.adapters.qgis.source_capability_probe', probe)
    owner, layer = _owner_layer()
    layer.name.return_value = 'trees'
    failing = MagicMock(side_effect=TimeoutError('late'))
    task = module.submit_query(owner, 'query', layer, 'read', failing, MagicMock(), dependencies=())
    # Nothing gives this reading up when the layer goes, and the memory of a layer that is gone is not to be read
    layer.name.side_effect = probe.is_remote_layer.side_effect = RuntimeError('deleted')
    task.finished(task.run())
    feedback.show_warning.assert_called_once_with(said, 'Read failed')
    layer.name.side_effect = probe.is_remote_layer.side_effect = None
    task = module.submit_query(owner, 'query', layer, 'read', failing, MagicMock(), quiet=True)
    task.finished(task.run())
    feedback.show_warning.assert_called_once()  # told already


def test_a_read_of_no_state_of_its_layer_goes_on_when_the_layer_changes(module):
    """The total of a file, whatever filters the layer meanwhile."""
    owner, layer = _owner_layer()
    delivered = MagicMock()
    task = module.submit_query(owner, 'query', layer, 'read', lambda _: 300, delivered, dependencies=())
    layer.subsetString.return_value = '"kind" = 2'
    layer.subsetStringChanged.connect.assert_not_called()
    task.finished(task.run())
    delivered.assert_called_once_with(300)


# --- read on the thread of the interface, a part at a time -----------------------------------------------------------

@pytest.fixture
def turns(module, monkeypatch):
    """``turns(count)``: the event loop turns, ``count`` times or until nothing is due; each slice lasts 3 steps."""
    import sys
    from types import SimpleNamespace
    due, clock, beside, over = [], [0.0], [], []

    def open_first(task):
        list(task.features(MagicMock(name='one feature')))
        return lambda: over.append(True)
    timer = SimpleNamespace(singleShot=lambda _wait, call: due.append(call))
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', SimpleNamespace(QTimer=timer, QCoreApplication=MagicMock()))
    monkeypatch.setitem(sys.modules, 'filter_mate.adapters.modules.long_reads', SimpleNamespace(
        long_file=lambda layer: 'its file' if layer.long is True else None,
        WRITTEN_AFTER=('beforeEditingStarted', 'beforeCommitChanges'), beside=lambda layer: beside,
        open_first=open_first))

    def monotonic():
        clock[0] += module.SLICE / 3.5
        return clock[0]
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=monotonic))

    def turn(count=1000):
        while due and count:
            count -= 1
            due.pop(0)()
        return len(due)
    turn.beside, turn.over = beside, over  # ``over``: the times the other tasks were left to open the file
    return turn


def _counted(read, seen, upto=10, closed=None):
    try:
        for number in range(upto):
            seen.append(number)
            yield
        return seen[-1]
    finally:
        if closed is not None:
            closed.append(True)


def test_a_read_in_slices_leaves_the_thread_between_two_of_them(module, turns):
    owner, layer = _owner_layer()
    seen, told, loading = [], [], MagicMock()
    task = module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, seen), told.append, loading,
                               in_slices=True)
    assert seen == [] and loading.call_args.args == (True,)  # nothing before the thread is given back
    turns(1)
    assert 0 < len(seen) < 6 and told == []
    turns()
    assert seen == list(range(10)) and told == [9] and loading.call_args.args == (False,)
    assert owner.query.task is None and task._layer is None


def test_a_read_in_slices_reads_the_layer_itself(module, turns):
    owner, layer = _owner_layer()
    told = []

    def compute(read):
        yield
        return read.features('request'), read.features('request', layer.other), read.isCanceled()
    module.submit_query(owner, 'query', layer, 'read', compute, told.append, in_slices=True)
    turns()
    assert told == [(layer.getFeatures.return_value, layer.other.getFeatures.return_value, False)]
    layer.getFeatures.assert_called_once_with('request')


@pytest.mark.parametrize('end', ['subsetStringChanged', 'cancel', 'another'])
def test_a_read_in_slices_is_given_up_with_what_it_holds_of_the_layer(module, turns, end):
    owner, layer = _owner_layer()
    seen, told, closed, settled = [], [], [], []
    task = module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, seen, closed=closed),
                               told.append, in_slices=True)
    task.when_settled(lambda: settled.append(True))
    turns(1)
    if end == 'cancel':
        owner.query.cancel()
    elif end == 'another':
        module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, []), told.append, in_slices=True)
    else:
        layer.subsetStringChanged.connect.call_args.args[0]()
    assert closed == [True] and settled == [True] and task._layer is None
    there = list(seen)
    turns()
    assert seen == there and told == ([9] if end == 'another' else [])


@pytest.mark.parametrize('written', ['beforeEditingStarted', 'beforeCommitChanges'])
def test_a_read_in_slices_lets_go_of_a_file_written_for_another_layer(module, turns, written):
    """2026-12-29: QGIS writes in a GeoPackage on the thread of the interface, where the iterator of the read holds it."""
    owner, layer = _owner_layer()
    other, seen, told, closed = MagicMock(), [], [], []
    turns.beside.append(other)
    task = module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, seen, closed=closed),
                               told.append, in_slices=True)
    turns(1)
    getattr(other, written).connect.call_args.args[0]()
    assert closed == [True] and task.isCanceled() and task._layer is None
    turns()
    assert told == [] and not other.dataChanged.connect.called  # what the other layer holds is not read


def test_a_task_goes_on_when_its_file_is_written_for_another_layer(module, turns):
    owner, layer = _owner_layer()
    turns.beside.append(MagicMock())
    module.submit_query(owner, 'query', layer, 'read', lambda _: [1], MagicMock())
    assert turns.beside[0].mock_calls == []


def test_a_read_in_slices_given_up_by_what_it_evaluates_ends_once(module, turns):
    owner, layer = _owner_layer()
    told, settled = [], []

    def compute(_read):
        owner.query.cancel()
        yield
        raise AssertionError('goes on')
    module.submit_query(owner, 'query', layer, 'read', compute, told.append, in_slices=True).when_settled(
        lambda: settled.append(True))
    assert turns() == 0 and told == [] and settled == [True]


def test_a_read_in_slices_that_fails_is_told_as_a_task_is(module, turns, monkeypatch):
    owner, layer = _owner_layer()
    told, loading = [], MagicMock()

    def compute(_read):
        yield
        raise ValueError('no such field')
    task = module.submit_query(owner, 'query', layer, 'read', compute, told.append, loading, quiet=True, in_slices=True)
    turns()
    assert told == [] and isinstance(task.error, ValueError) and loading.call_args.args == (False,)


@pytest.fixture
def opening(module, monkeypatch):
    """The tasks that have QGIS open a file."""
    import sys
    tasks = []
    manager = sys.modules['qgis.core'].QgsApplication.taskManager.return_value
    monkeypatch.setattr(manager, 'addTask', tasks.append)
    return tasks


@pytest.mark.parametrize('opened', [True, False])
def test_a_long_file_is_opened_by_a_task_before_it_is_read_in_slices(module, turns, opening, opened):
    """2026-12-28: QGIS read a GeoJSON of 300 000 places whole again to open it, 0.6 s on the thread of the interface,
    after each filter. Not opened by the task, it is by the read, which says what fails."""
    owner, layer = _owner_layer()
    layer.long, told, seen = True, [], []
    module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, seen), told.append, in_slices=True)
    task, = opening
    assert turns() == 0 and seen == []
    task.source.getFeatures.side_effect = None if opened else OSError('gone')
    task.finished(task.run())
    task.source.getFeatures.assert_called_once()
    layer.getFeatures.assert_not_called()
    turns()
    assert told == [9] and len(opening) == 1  # once, whatever the slices


def test_a_read_in_slices_given_up_while_its_file_is_opened_reads_nothing(module, turns, opening):
    owner, layer = _owner_layer()
    layer.long, told, seen, settled = True, [], [], []
    module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, seen), told.append,
                        in_slices=True).when_settled(lambda: settled.append(True))
    owner.query.cancel()
    task, = opening
    assert task.isCanceled() and settled == [True]
    task.finished(False)
    turns()
    assert seen == [] and told == [] and settled == [True]


@pytest.mark.parametrize('end', ['read', 'given up as it is opened', 'given up once opened'])
def test_no_other_task_opens_the_file_until_it_is_read_in_slices(module, turns, opening, end):
    """2026-12-29: the task that waited for its turn took what the one before had opened, and the thread of the interface
    opened the GeoJSON again, 0.45 s in a row."""
    owner, layer = _owner_layer()
    layer.long, told, over = True, [], []

    def compute(read):
        yield
        over.append(list(turns.over))
        found = read.features('request')
        over.append(list(turns.over))
        return found
    layer.getFeatures.side_effect = lambda _request: over.append(list(turns.over)) or 'its features'
    module.submit_query(owner, 'query', layer, 'read', compute, told.append, in_slices=True)
    task, = opening
    success = task.run()
    if end == 'given up as it is opened':
        owner.query.cancel()
    task.finished(success)
    if end == 'given up once opened':
        assert turns.over == []
        owner.query.cancel()
    assert turns.over == ([] if end == 'read' else [True])
    turns()
    # Given back as soon as it reads: the others do not wait for its last feature
    assert turns.over == [True] and (told, over) == ((['its features'], [[], [], [True]]) if end == 'read' else ([], []))


def test_the_signals_that_give_a_read_up_can_be_chosen(module, turns):
    owner, layer = _owner_layer()
    module.submit_query(owner, 'query', layer, 'read', lambda read: _counted(read, []), MagicMock(), in_slices=True,
                        given_up_by=('willBeDeleted', 'beforeCommitChanges'))
    layer.willBeDeleted.connect.assert_called_once()
    layer.beforeCommitChanges.connect.assert_called_once()
    layer.dataChanged.connect.assert_not_called()


@pytest.mark.parametrize('canceled', [False, True])
def test_a_failure_keeps_nothing_of_what_the_task_opened(module, caplog, canceled):
    """The error lives until finished(), on the main thread, and its frames held a layer the worker had opened. One that
    was given up has nothing to say."""
    held = []

    class Opened:
        def __del__(self):
            held.append('gone')

    def compute(task):
        opened = Opened()
        if canceled:
            task.cancel()
        raise ValueError(opened is None)
    task = module.SnapshotQueryTask('read', MagicMock(), compute, MagicMock())
    assert not task.run() and isinstance(task.error, ValueError) and held == ['gone']
    task.finished(False)
    assert ('Snapshot query failed (ValueError)' in caplog.text) is not canceled


@pytest.mark.parametrize('raised', [
    'while another is handled', 'from one met before', 'while one raised from another is handled',
    pytest.param('in a group', marks=pytest.mark.skipif(not hasattr(builtins, 'ExceptionGroup'), reason='Python 3.11'))])
def test_a_failure_that_comes_with_another_keeps_nothing_either(module, raised):
    """2026-12-30: the trace of the first error stayed, on the one the task keeps: what was being read when it was raised
    went out of the task with it, and QGIS closed it on the thread of the interface (a crash: -11 on 3.44 and 4.4)."""
    held = []

    class Opened:
        def __del__(self):
            held.append('gone')

    def first():
        opened = Opened()
        raise KeyError(opened is None)

    def met():
        try:
            first()
        except KeyError as error:
            return error

    def compute(_task):
        if raised == 'from one met before':
            raise ValueError('not read') from met()
        if raised == 'in a group':
            raise builtins.ExceptionGroup('not read', [ValueError('one'), met()])
        try:
            try:
                first()
            except KeyError as error:
                if raised.startswith('while one'):
                    raise LookupError('no such row') from error
                raise ValueError('not read')
        except LookupError:
            raise ValueError('not read')
    task = module.SnapshotQueryTask('read', MagicMock(), compute, MagicMock())
    assert not task.run() and held == ['gone']
    with_it = task.error.exceptions[1] if raised == 'in a group' else task.error.__cause__ or task.error.__context__
    assert isinstance(with_it, LookupError), "the errors themselves stay, for who reads them"


def test_an_error_that_cannot_be_written_in_loses_its_trace_too(module):
    """A frozen dataclass refuses ``__traceback__ = None``: ``run()`` would have ended on that refusal, in QGIS. Since
    Python 3.11 ``contextlib`` meets the same refusal, and the error the task keeps is that one, raised while handling
    the first."""
    import dataclasses

    @dataclasses.dataclass(frozen=True)
    class Refused(Exception):
        why: str = ''

    def compute(_task):
        raise Refused('no')
    task = module.SnapshotQueryTask('read', MagicMock(), compute, MagicMock())
    assert not task.run()
    error, errors = task.error, []
    while error is not None:
        errors.append(error)
        error = error.__context__
    assert any(isinstance(error, Refused) for error in errors) and not any(error.__traceback__ for error in errors)


@pytest.mark.parametrize('raised', ['alone', 'while another is handled'])
@pytest.mark.parametrize('kept', ['the read is kept', 'nobody keeps the read'])
def test_a_read_in_slices_that_fails_keeps_nothing_of_the_file(module, turns, kept, raised):
    """2026-12-30: its error held its trace, the trace the read, and the read its error: what it read of the file stayed
    open until Python looked for what nothing reaches. A save in that SpatiaLite waited 5 s and was refused; after four
    such reads of one file, the fifth held QGIS with no end (3.44 and 4.4). The same for an error raised while that one
    is handled, which is the one kept."""
    import gc
    gone = []

    class Features:
        def __iter__(self):
            return iter([1, 2, 3])

        def __del__(self):
            gone.append(True)
    owner, layer = _owner_layer()
    layer.getFeatures.side_effect = lambda _request: Features()

    def steps(features):
        for _feature in features:
            yield
            raise ValueError('not read')

    def compute(read):
        try:
            yield from steps(read.features('request'))
        except ValueError:
            if raised == 'alone':
                raise
            raise LookupError('no such row')
    gc.disable()  # what a cycle holds would go here by chance
    try:
        read = module.submit_query(owner, 'query', layer, 'read', compute, MagicMock(), in_slices=True)
        if kept.startswith('nobody'):
            read = None
        turns()
        assert owner.query.task is None and gone == [True]
        assert read is None or isinstance(read.error, ValueError if raised == 'alone' else LookupError)
    finally:
        gc.enable()


@pytest.mark.parametrize('in_slices', [False, True], ids=['a task', 'in slices'])
def test_a_delivery_that_fails_keeps_nothing_of_what_was_read(module, turns, in_slices):
    """2026-12-30: the error of a delivery was kept with its trace: its frames held the task, or the read in slices, and
    what it had found with it, until Python looked for what nothing reaches."""
    import gc
    gone = []

    class Found:
        def __del__(self):
            gone.append(True)

    def deliver(_found):
        raise ValueError('not shown')

    def steps(_read):
        yield
        return Found()
    gc.disable()  # what a cycle holds would go here by chance
    try:
        if in_slices:
            owner, layer = _owner_layer()
            read = module.submit_query(owner, 'query', layer, 'read', steps, deliver, in_slices=True)
            turns()
        else:
            read = module.SnapshotQueryTask('read', MagicMock(), lambda _task: Found(), deliver)
            assert read.run()
            read.finished(True)
        assert isinstance(read.error, ValueError) and not read.error.__traceback__ and not gone
        read = None
        assert gone == [True]
    finally:
        gc.enable()


def test_an_error_that_has_its_own_way_with_traces_loses_its_trace_too(module):
    """``with_traceback`` written again by an error, that refuses or keeps the trace: the one of every error is called."""
    class Keeps(Exception):
        def with_traceback(self, _trace):
            raise TypeError('mine')

    def compute(_task):
        raise Keeps()
    task = module.SnapshotQueryTask('read', MagicMock(), compute, MagicMock())
    assert not task.run() and isinstance(task.error, Keeps) and task.error.__traceback__ is None


def test_a_read_here_can_fail_without_a_word_to_the_user(module, monkeypatch):
    import sys
    import types
    feedback, core = types.ModuleType('feedback'), types.ModuleType('qgis.PyQt.QtCore')
    feedback.show_warning, core.QCoreApplication = MagicMock(), MagicMock()
    monkeypatch.setitem(sys.modules, 'filter_mate.infrastructure.feedback', feedback)
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', core)
    layer = MagicMock()
    layer.getFeatures.side_effect = OSError('gone')
    assert module.read_now(layer, lambda read: list(read.features(None)), quiet=True) == (False, None)
    feedback.show_warning.assert_not_called()
    assert module.read_now(layer, lambda read: list(read.features(None))) == (False, None)
    feedback.show_warning.assert_called_once()
