"""The lists of EXPLORING offer what the filter of the layer hides (ui/controllers/whole_choices.py): for « Add », and for
« Replace » while « Filter directly » is on, where each choice is the filter (the bench of 20/12/2026: after the first
choice the list of one feature offered only the feature it left, and NULL). The whole way in QGIS is
tests/qgis_headless/check_native_direct.py."""
import importlib
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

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


# --- the list of several features follows the filter of the layer (25/12/2026) ---------------------------------------

@pytest.fixture
def lists(real_qt, monkeypatch):  # noqa: F811
    """The follower of a dock whose layer is « quarters », and the list of several features."""
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    monkeypatch.setattr(whole, "QgsVectorLayer", Layer)
    monkeypatch.setattr(whole, "is_layer_valid", lambda _layer: True)
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "counts_cheaply", lambda layer: not getattr(layer, "service", False))
    layer = Layer()
    layer.subsetStringChanged = MagicMock()
    several = MagicMock(layer=layer)
    several.isVisible.return_value = True
    several.currentSelectedFeatures.return_value = [["1", 1, True]]
    follower = SimpleNamespace(
        _dock=SimpleNamespace(widgets_initialized=True, current_layer=layer, _filtering_in_progress=False,
                              _exploring_cache=None, invalidate_expression_cache=MagicMock(),
                              _exploring_ctrl=MagicMock()),
        _heard={}, _listed={}, _timer=MagicMock(), _changed=MagicMock(), forget_layers=lambda: None,
        hides=lambda _layer: False, _several=lambda: several, _read_one_again=MagicMock(),
        _read_several_again=MagicMock(), of=MagicMock(), _list=several)
    for name in ("follow", "_follow_filter", "_take_list"):
        setattr(follower, name, MethodType(getattr(whole.WholeChoices, name), follower))
    return SimpleNamespace(follower=follower, several=several, layer=layer)


def test_the_filter_of_the_layer_is_heard_once(lists):
    lists.follower.follow()
    lists.follower.follow()
    lists.layer.subsetStringChanged.connect.assert_called_once_with(lists.follower._changed)
    lists.follower._dock.current_layer = other = Layer()  # another project, the same id
    other.subsetStringChanged = MagicMock()
    lists.follower.follow()
    other.subsetStringChanged.connect.assert_called_once_with(lists.follower._changed)


def test_the_list_shown_follows_the_filter_and_nothing_else_is_read(lists):
    lists.follower.follow()
    lists.several.follow_filter.assert_called_once_with()
    lists.follower._read_one_again.assert_not_called()
    lists.follower._read_several_again.assert_not_called()
    lists.follower._dock._exploring_ctrl.exploring_link_widgets.assert_not_called()  # it offers what is ticked


def test_the_list_out_of_sight_or_of_another_layer_is_not_read(lists):
    lists.several.isVisible.return_value = False
    lists.follower.follow()
    lists.several.isVisible.return_value, lists.several.layer = True, Layer()
    lists.follower.follow()
    lists.several.follow_filter.assert_not_called()


def test_with_nothing_ticked_the_list_of_one_feature_is_let_go(lists):
    """Linked, it offered what a text searched in the other list had let through under the filter before."""
    lists.several.isVisible.return_value = False
    lists.several.currentSelectedFeatures.return_value = False
    lists.follower.follow()
    lists.follower._dock._exploring_ctrl.exploring_link_widgets.assert_called_once_with()
    lists.follower._dock._exploring_ctrl = None  # the dock closes
    lists.follower.follow()


@pytest.mark.parametrize("service, let_through, linked", [
    (False, [["2", 2]], True), (True, [["2", 2]], False), (True, False, True)])
def test_the_rows_a_text_lets_through_are_not_asked_of_a_web_service(lists, service, let_through, linked):
    """Its answer was taken for the choice: these features selected on the map, the group changed."""
    lists.layer.service = service
    lists.several.currentSelectedFeatures.return_value = False
    lists.several.currentVisibleFeatures.return_value = let_through
    lists.follower.follow()
    assert lists.follower._dock._exploring_ctrl.exploring_link_widgets.called is linked


def test_the_list_made_again_offers_what_the_filter_hides_as_the_first_one_did(lists):
    """« Add »: read before it was told to read the whole layer, it offered only what the filter leaves."""
    lists.follower.hides = lambda _layer: True
    lists.follower.follow()
    lists.follower._read_several_again.reset_mock()
    lists.follower.follow()
    lists.follower._read_several_again.assert_not_called()
    other = MagicMock(layer=lists.layer)
    lists.follower._several = lambda: other
    lists.follower._dock._filtering_in_progress = True
    lists.follower.follow()
    lists.follower._dock._filtering_in_progress = False
    lists.follower.follow()
    lists.follower.follow()
    lists.follower._read_several_again.assert_called_once_with()


def test_the_list_the_dock_made_again_is_heard_as_the_first_one(lists):
    """It makes another when a layer is removed: nobody told it what to read, nor heard it shown."""
    lists.follower.follow()
    lists.several.shown.connect.assert_not_called()
    other = MagicMock(layer=lists.layer)
    lists.follower._several = lambda: other
    lists.follower.follow()
    lists.follower.follow()
    other.shown.connect.assert_called_once_with(lists.follower._changed)
    assert other.reads is lists.follower.of
    lists.follower._read_several_again.assert_not_called()


def test_a_list_deleted_meanwhile_ends_nothing(lists):
    lists.several.follow_filter.side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    lists.follower.follow()


def test_while_a_filter_runs_the_list_waits(lists):
    lists.follower._dock._filtering_in_progress = True
    lists.follower.follow()
    lists.several.follow_filter.assert_not_called()
    lists.follower._timer.start.assert_called_once_with(300)


def test_a_list_that_takes_what_the_filter_hides_is_read_the_other_way(lists):
    lists.follower.hides = lambda _layer: True
    lists.follower.follow()
    lists.follower._read_several_again.assert_called_once_with()
    lists.several.follow_filter.assert_not_called()
