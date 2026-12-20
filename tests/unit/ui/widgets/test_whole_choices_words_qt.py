"""The lists of EXPLORING offer what the filter of the layer hides (ui/controllers/whole_choices.py): for « Add », and for
« Replace » while « Filter directly » is on, where each choice is the filter (the bench of 20/12/2026: after the first
choice the list of one feature offered only the feature it left, and NULL). The whole way in QGIS is
tests/qgis_headless/check_native_direct.py."""
import importlib
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import PKG, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
OPERATORS = {"AND": 0, "AND NOT": 1, "OR": 2}


class Layer:
    def id(self):
        return "quarters"


def _dock(word):
    """A dock whose layer has ``word`` in FILTERING: None for « Replace », else the operator of the source layer."""
    filtering = {"has_combine_operator": word is not None, "source_layer_combine_operator": word or ""}
    return SimpleNamespace(PROJECT_LAYERS={"quarters": {"filtering": filtering}},
                           _combine_operator_to_index=lambda operator: OPERATORS.get(operator, 0))


@pytest.fixture
def words(real_qt, monkeypatch):  # noqa: F811
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    direct = [False]
    monkeypatch.setattr(whole.store, "direct", lambda *_args, **_kwargs: direct[0])

    def takes_hidden(word, on):
        direct[0] = on
        return whole.WholeChoices.adds(SimpleNamespace(_dock=_dock(word)), Layer())
    return takes_hidden


def test_add_offers_what_the_filter_hides_with_the_option_or_without(words):
    assert words("OR", False) and words("OR", True)


def test_replace_offers_it_while_each_choice_filters_only(words):
    assert words(None, True)
    assert not words(None, False)  # the lists show what the filter left, to explore it


def test_refine_and_exclude_never_offer_it(words):
    for word in ("AND", "AND NOT"):
        assert not words(word, False) and not words(word, True)
