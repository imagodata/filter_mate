"""The feature list of a source read in tasks: web service rules only for web services (review of #193, M7 / M8)."""
import ast
import sys
import time
import types
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

PATH = Path(__file__).resolve().parents[4] / 'ui/widgets/custom_widgets.py'


class Request:
    class Flag:
        NoFlags = 0
        NoGeometry = 1

    def __init__(self):
        self.limit = None
        self.attributes = None
        self.expression = None

    def setFlags(self, flags):
        return self

    def setLimit(self, limit):
        self.limit = limit
        return self

    def setSubsetOfAttributes(self, attributes, fields=None):
        self.attributes = list(attributes)
        return self

    def setFilterExpression(self, expression):
        self.expression = expression
        return self


class Expression:
    def __init__(self, text):
        self.text = text

    def needsGeometry(self):
        return False

    def isField(self):
        return True

    def isValid(self):
        return True

    def referencedColumns(self):
        return {self.text}

    def hasParserError(self):
        return False


def _method(name, extra=None):
    tree = ast.parse(PATH.read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
               and node.name == 'QgsCheckableComboBoxFeaturesListPickerWidget')
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {'__name__': 'filter_mate.ui.widgets.custom_widgets', '__package__': 'filter_mate.ui.widgets',
                 'is_layer_valid': lambda layer: True, 'QgsFeatureRequest': Request, 'QgsExpression': Expression,
                 'feature_picker_limit': lambda: 1000, 'time': time}
    if extra:
        namespace.update(extra)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(PATH), 'exec'), namespace)
    return namespace[name]


@pytest.fixture
def widget(monkeypatch):
    def make(service, refusal=None, rows=1500, expression_refusal=None):
        async_query = types.ModuleType('filter_mate.adapters.qgis.async_query')
        async_query.submit_query = MagicMock()
        async_query.expression_refusal = lambda expression, fields: None
        async_query.read_refusal = MagicMock(return_value=refusal)
        async_query.refusal_message = lambda reason: 'refused: ' + reason
        async_query.ImmediateRead = lambda layer: SimpleNamespace(
            features=lambda request: iter(range(rows if request.limit is None else min(rows, request.limit))),
            isCanceled=lambda: False)
        async_query.SYNTAX = 'syntax'
        async_query.read_now = lambda layer, compute: (True, compute(async_query.ImmediateRead(layer)))
        if expression_refusal is not None:
            async_query.expression_refusal = lambda expression, fields: expression_refusal
        probe = types.ModuleType('filter_mate.adapters.qgis.source_capability_probe')
        probe.capability_for_layer = lambda layer: SimpleNamespace(
            is_remote_service=service, key_list_limit=500 if service else None)
        feedback = types.ModuleType('filter_mate.infrastructure.feedback')
        feedback.show_warning = MagicMock()
        for module in (async_query, probe, feedback):
            monkeypatch.setitem(sys.modules, module.__name__, module)
        layer = MagicMock()
        layer.id.return_value = 'layer'
        layer.subsetString.return_value = ''
        rows_widget = MagicMock()
        rows_widget.getLimit.return_value = 1000
        rows_widget.getIdentifierFieldName.return_value = 'id'
        rows_widget.getDisplayExpression.return_value = 'name'
        rows_widget.getFilterExpression.return_value = ''
        widget_class = type('Widget', (), {
            '_row_from_feature': staticmethod(lambda feature, identifier, expression, expr, context: ('row', feature)),
            '_build_identifier_lookup_request': staticmethod(lambda *args: Request()),
            '_combine_filter_expressions': staticmethod(_method('_combine_filter_expressions'))})
        state = widget_class()
        state.__dict__.update(
            layer=layer, list_widgets={'layer': rows_widget}, _sort_order='ASC', tr=lambda text: text,
            getCheckedFeatureIds=lambda: [], _identifier_field_of_layer=lambda name: name,
            _identifier_is_numeric=lambda: True, _make_display_evaluator=MagicMock(return_value=(None, None)),
            _row_attributes=lambda expression, identifier: ['id', 'name'], _population_loading=MagicMock(),
            _search_expression=MagicMock(), _display_expression_sql=MagicMock(),
            _apply_population=MagicMock(), _recover_remote_rows=MagicMock(), select_all=MagicMock(), bringRows=MagicMock(),
            _rows_to_keep=lambda list_widget: [], _to_search=lambda list_widget: '',
            _read_layer=lambda: layer, _hidden_rows=lambda list_widget, rows: set(),
            _defer_populate_while_canvas_draws=lambda *args: False, _orders_server_side=lambda: True)
        state._say_refused = MethodType(_method('_say_refused'), state)
        state._populate = MethodType(_method('_populate_features_async'), state)
        return SimpleNamespace(state=state, submit=async_query.submit_query, warning=feedback.show_warning,
                               rows=rows_widget)
    return make


def test_select_all_on_a_network_database_loads_every_row(widget):
    env = widget(service=False)
    env.state._populate('name', force_full=True)
    compute, deliver = env.submit.call_args.args[4], env.submit.call_args.args[5]
    task = SimpleNamespace(features=lambda request: iter(range(1500)), isCanceled=lambda: False)
    rows, truncated, scanned = compute(task)
    assert len(rows) == 1500 and truncated is False
    deliver((rows, truncated, scanned))
    env.warning.assert_not_called()
    env.state._apply_population.assert_called_once()


def test_select_all_on_a_service_is_bounded_by_its_key_limit(widget):
    env = widget(service=True)
    env.state._populate('name', force_full=True)
    compute, deliver = env.submit.call_args.args[4], env.submit.call_args.args[5]
    task = SimpleNamespace(features=lambda request: iter(range(1500)), isCanceled=lambda: False)
    rows, truncated, scanned = compute(task)
    assert len(rows) == 500 and truncated is True
    deliver((rows, truncated, scanned))
    assert 'safe selection limit' in env.warning.call_args.args[0]
    env.state._apply_population.assert_not_called()


def test_a_list_a_worker_cannot_read_is_refused_with_its_reason_on_a_service(widget):
    env = widget(service=True, refusal='virtual_field')
    env.state._populate('name')
    env.submit.assert_not_called()
    assert env.warning.call_args.args[0] == 'refused: virtual_field'


def test_a_list_a_worker_cannot_read_is_read_as_before_on_a_network_database(widget):
    env = widget(service=False, refusal='virtual_field', rows=3)
    env.state._populate('name')
    env.submit.assert_not_called()
    env.warning.assert_not_called()
    env.state._make_display_evaluator.assert_called_once_with('name', worker=False)
    env.state._apply_population.assert_called_once()
    assert env.state._apply_population.call_args.args[1] == [('row', 0), ('row', 1), ('row', 2)]


def test_list_reads_only_the_row_fields():
    """A virtual field nobody displays is not evaluated, so it cannot refuse the list (M8)."""
    method = _method('_row_attributes')
    fields = MagicMock()
    fields.indexOf.side_effect = lambda name: 0 if name == 'name' else -1
    state = SimpleNamespace(layer=MagicMock(fields=MagicMock(return_value=fields)))
    assert method(state, 'name', 'id') == ['id', 'name']
    assert method(state, '', None) == []


@pytest.mark.parametrize('service', [True, False])
def test_an_invalid_display_expression_is_listed_in_a_task(widget, service):
    """A display naming a removed field reaches nothing live: NULL rows, as before 5.1, not a refusal."""
    env = widget(service=service, expression_refusal='syntax')
    env.state._populate('"removed_field"')
    env.submit.assert_called_once()
    env.warning.assert_not_called()


LINK = '"name" LIKE \'east%\''


def test_the_link_expression_filters_the_rows_read(widget):
    """Audit of 2026-11-24: the multiple list of EXPLORING never applied the custom expression of the link
    ("name" LIKE 'east%' left the four rows displayed)."""
    env = widget(service=False, rows=4)
    env.rows.getFilterExpression.return_value = LINK
    env.state._populate('name')
    compute = env.submit.call_args.args[4]
    seen = []
    task = SimpleNamespace(features=lambda request: seen.append(request) or iter([0, 1]), isCanceled=lambda: False)
    rows, truncated, scanned = compute(task)
    assert seen[0].expression == f"({LINK})"
    assert [fid for _, fid in rows] == [0, 1]


def test_the_link_expression_combines_with_the_search(widget):
    env = widget(service=False, rows=4)
    env.rows.getFilterExpression.return_value = LINK
    env.state._populate('name', search_text='eastern')
    compute = env.submit.call_args.args[4]
    seen = []
    task = SimpleNamespace(features=lambda request: seen.append(request) or iter([]), isCanceled=lambda: False)
    compute(task)
    assert LINK in seen[0].expression and 'AND' in seen[0].expression


def test_the_link_expression_filters_the_rows_read_synchronously(widget, monkeypatch):
    """The same through the synchronous path, taken by the local layers of the audit."""
    import types as _types
    env = widget(service=False, rows=4)
    probe = _types.ModuleType('filter_mate.adapters.qgis.source_capability_probe')
    probe.counts_cheaply = lambda layer: True
    monkeypatch.setitem(sys.modules, probe.__name__, probe)
    env.rows.getFilterExpression.return_value = LINK
    env.rows.getLimit.return_value = 0
    env.rows.count.return_value = 0
    seen = []
    env.state._request_of_rows = MethodType(_method('_request_of_rows'), env.state)
    populate_sync = MethodType(
        _method('_populate_features_sync', {'safe_iterate_features': lambda layer, request: seen.append(request)
                                            or iter([0, 1, 2, 3]), 'POPULATE_DEDUPE_SECONDS': 3.0}), env.state)
    populate_sync('name')
    assert seen[0].expression == f"({LINK})"
    env.state._apply_population.assert_called_once()
