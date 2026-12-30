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

    def subsetString(self):  # noqa: N802 - QGIS name
        return ""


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
    layer = Layer()
    layer.subsetStringChanged = MagicMock()
    several = MagicMock(layer=layer)
    several.isVisible.return_value, several.hidesChoice.return_value, several.awaitsTicks.return_value = True, False, False
    several.currentSelectedFeatures.return_value = [["1", 1, True]]
    follower = SimpleNamespace(
        _dock=SimpleNamespace(widgets_initialized=True, current_layer=layer, _filtering_in_progress=False,
                              _exploring_cache=None, invalidate_expression_cache=MagicMock(),
                              _exploring_ctrl=MagicMock()),
        _heard={}, _listed={}, _timer=MagicMock(), _changed=MagicMock(), forget_layers=lambda: None,
        hides=lambda _layer: False, _several=lambda: several, _read_one_again=MagicMock(),
        _read_several_again=MagicMock(), of=MagicMock(), _list=several, _stepped={}, _copies={},
        _followed={}, _filters={}, _reselect=None, _select_again=MagicMock())
    for name in ("follow", "_follow_filter", "_take_list", "step_taken", "let_go", "_rows_came", "_layers_leave",
                 "_shows_choice_again"):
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


def test_the_list_out_of_sight_or_of_another_layer_is_not_read(lists):
    lists.several.isVisible.return_value = False
    lists.follower.follow()
    lists.several.isVisible.return_value, lists.several.layer = True, Layer()
    lists.follower.follow()
    lists.several.follow_filter.assert_not_called()


def test_the_list_of_one_feature_follows_in_any_case(lists):
    """Linked, it offered what a text searched in the other list had let through under the filter before, or nothing
    when the new one hides all that is ticked there."""
    lists.several.isVisible.return_value = False
    lists.follower.follow()
    lists.follower._dock._exploring_ctrl.exploring_link_widgets.assert_called_once_with()
    lists.follower._dock._exploring_ctrl = None  # the dock closes
    lists.follower.follow()


def test_the_list_made_again_offers_what_the_filter_hides_as_the_first_one_did(lists):
    """« Add »: read before it was told to read the whole layer, it offered only what the filter leaves."""
    lists.follower.hides = lambda _layer: True
    lists.follower.follow()
    lists.follower._read_several_again.reset_mock()
    lists.follower.follow()
    lists.follower._read_several_again.assert_not_called()
    other = MagicMock(layer=lists.layer, awaitsTicks=lambda: False)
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
    other = MagicMock(layer=lists.layer, awaitsTicks=lambda: False)
    lists.follower._several = lambda: other
    lists.follower.follow()
    lists.follower.follow()
    other.shown.connect.assert_called_once_with(lists.follower._changed)
    other.populationFinished.connect.assert_called_once_with(lists.follower._rows_came)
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


# --- after Undo and Redo: tests/unit/ui/widgets/test_step_lets_ticks_go_qt.py has the list itself ---

def test_a_step_of_a_layer_that_leaves_is_forgotten(lists):
    lists.layer.subsetString = lambda: "museum"
    lists.follower.step_taken(lists.layer)
    assert lists.follower._stepped == {"quarters": "museum"}
    lists.follower._layers_leave(["trees"])
    assert lists.follower._stepped
    lists.follower._layers_leave(["quarters"])
    assert not lists.follower._stepped


def test_a_step_waits_for_the_list_of_its_layer(lists):
    lists.layer.subsetString = lambda: ""
    lists.follower.step_taken(lists.layer)
    lists.several.takenAway.return_value = {"1"}
    lists.several.layer = Layer()  # the list still shows another one
    lists.follower.let_go(lists.layer)
    lists.follower._dock._exploring_ctrl.forget_ticks.assert_not_called()
    lists.several.layer = lists.layer
    lists.follower.let_go(lists.layer)
    lists.follower.let_go(lists.layer)
    lists.follower._dock._exploring_ctrl.forget_ticks.assert_called_once_with({"1"})


def test_the_copy_without_the_filter_is_kept_until_the_layer_is_edited(lists, monkeypatch):
    """The band asks for what « Exclude » hid each time it is written: the file was opened again each time."""
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    made, layer, follower = [], lists.layer, lists.follower
    monkeypatch.setattr(whole, "whole_copy", lambda _layer: made.append(object()) or made[-1])
    layer.providerType, layer.isEditable, follower._follow_layer = lambda: "ogr", lambda: False, MagicMock()
    layer.subsetString = lambda: "a filter"
    for name in ("without_filter", "_copy"):
        setattr(follower, name, MethodType(getattr(whole.WholeChoices, name), follower))
    assert follower.without_filter(layer) is follower.without_filter(layer) is made[0] and len(made) == 1
    follower._follow_layer.assert_called_once_with(layer)  # its changes are heard: another copy then
    layer.isEditable = lambda: True
    assert follower.without_filter(layer) is None
    layer.isEditable, layer.subsetString = lambda: False, lambda: ""
    assert follower.without_filter(layer) is None  # it hides nothing
    follower._copies, follower._beyond, follower.sender = {layer.id(): made}, ("asked", (1, ["a name"])), lambda: layer
    follower._dock._fm_native = MagicMock()
    whole.WholeChoices._stale(follower)  # edited: what it hides is read again too
    assert not follower._copies and follower._beyond is None
    follower._dock._fm_native.extras().schedule_strip.assert_called_once_with()
    for native in (SimpleNamespace(extras=lambda: None), None):  # the band is not made yet
        follower._dock._fm_native = native
        whole.WholeChoices._stale(follower)
    for gone in (whole.WholeChoices.forget, lambda follower: follower._layers_leave(["quarters"])):
        follower._beyond = ("asked", (1, ["a name"]))
        gone(follower)
        assert follower._beyond is None


# --- « One » emptied while another layer leaves the project (30/12/2026) ---------------------------------------------

@pytest.mark.parametrize("emptied", [True, False])
def test_the_list_of_one_feature_gets_its_layer_back_only_when_it_has_none(lists, emptied):
    """With the names it had: a layer given to it brings its own. The feature is not looked for, nor let go: « Exclude »
    hides it, and it stays chosen."""
    whole = importlib.import_module(PKG + ".ui.controllers.whole_choices")
    picker = MagicMock()
    picker.layer.return_value, picker.displayExpression.return_value = None if emptied else lists.layer, "name"
    setattr(lists.follower._dock, whole.PICKER, picker)
    whole.WholeChoices.give_one_its_layer_back(lists.follower, lists.layer)
    done = [name for name, *_ in picker.method_calls if name not in ("layer", "displayExpression")]
    assert done == (["setLayer", "setDisplayExpression"] if emptied else [])
    if emptied:
        picker.setLayer.assert_called_once_with(lists.layer)
        picker.setDisplayExpression.assert_called_once_with("name")
    lists.follower._dock._exploring_ctrl.single_selection_emptied.assert_not_called()
