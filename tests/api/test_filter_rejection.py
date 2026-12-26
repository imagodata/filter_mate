"""A filter the server refuses keeps the reason of its refusal."""
import pytest

from filtermate_api.accessors import FilterRejected
from filtermate_api.accessors.qgis import QGISFilterMateAccessor


def test_strict_qgis_call_keeps_the_paired_reason(monkeypatch):
    from filtermate_api.accessors import qgis as module
    monkeypatch.setattr(module, 'run_on_main_thread', lambda fn, *args, **kwargs: fn(*args, **kwargs))
    monkeypatch.setattr(module, '_unless_busy', lambda fn, *args, **kwargs: fn(*args, **kwargs))

    class PublicAPI:
        def apply_filter(self, **kwargs):
            raise AssertionError('The strict API must be selected')

        def apply_filter_strict(self, **kwargs):
            raise ValueError('Unsupported part: left(nom, 3)')

    accessor = QGISFilterMateAccessor(PublicAPI(), None)
    with pytest.raises(FilterRejected, match='Unsupported part: left'):
        accessor.apply_filter('communes', 'left(nom, 3)', 'test')
