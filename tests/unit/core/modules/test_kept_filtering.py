"""FILTERING keeps its layers to filter, its relation and its distance under another panel, on another layer."""
import pytest

from core.modules.kept_filtering import kept

pytestmark = pytest.mark.unit
SET = dict(has_layers_to_filter=True, layers_to_filter=["roads", "plots", "shops"], has_geometric_predicates=True,
           geometric_predicates=["Intersect"], has_buffer_value=True, buffer_value=150.0)


def there(layer_id):
    return layer_id != "gone"


def test_a_layer_with_nothing_of_its_own_takes_everything_but_itself():
    """Decided on 20/12/2026 (« Tout garder »): the panel above is replaced, FILTERING below stays as it was set."""
    assert kept(SET, {}, "shops", there) == dict(layers_to_filter=["roads", "plots"],
                                                 geometric_predicates=["Intersect"], buffer_value=150.0)
    taken = kept(SET, {}, "tourism", there)
    assert taken["layers_to_filter"] == ["roads", "plots", "shops"]
    assert taken["geometric_predicates"] is not SET["geometric_predicates"]  # a copy: two layers, two lists


def test_what_the_layer_has_of_its_own_stays_one_option_at_a_time():
    """« + » measures a distance for the layer of the panel it makes: it is not replaced by that of another one."""
    own = dict(has_geometric_predicates=True, geometric_predicates=["Touch"], has_buffer_value=True, buffer_value=50.0)
    assert kept(SET, own, "tourism", there) == dict(layers_to_filter=["roads", "plots", "shops"])
    ticked = dict(own, has_layers_to_filter=True, layers_to_filter=["roads"])
    assert kept(SET, ticked, "tourism", there) == {}
    # A box unchecked, a list emptied, no distance: nothing of its own
    unused = dict(has_layers_to_filter=False, layers_to_filter=["roads"], has_geometric_predicates=True,
                  geometric_predicates=[], has_buffer_value=True, buffer_value=0.0)
    assert set(kept(SET, unused, "tourism", there)) == {"layers_to_filter", "geometric_predicates", "buffer_value"}


def test_nothing_is_taken_of_what_the_layer_left_does_not_use():
    assert kept({}, {}, "tourism", there) == {}
    off = dict(SET, has_layers_to_filter=False, has_buffer_value=False)
    assert kept(off, {}, "tourism", there) == dict(geometric_predicates=["Intersect"])
    assert kept(dict(SET, buffer_value=0.0, geometric_predicates=[]), {}, "tourism", there) == dict(
        layers_to_filter=["roads", "plots", "shops"])


def test_a_layer_to_filter_the_project_no_longer_has_is_left_behind():
    gone = dict(SET, layers_to_filter=["gone", "roads", None])
    assert kept(gone, {}, "tourism", there)["layers_to_filter"] == ["roads"]
    only = dict(has_layers_to_filter=True, layers_to_filter=["gone", "tourism"])
    assert kept(only, {}, "tourism", there) == {}  # itself and a layer gone: no layer to filter is none set


def test_what_a_layer_took_of_filtering_follows_it_again_until_it_is_set_for_that_layer():
    """Review of 20/12/2026: taken once, the options were the layer's own from then on, and FILTERING set otherwise
    under the first panel came back to an old copy of itself under the second."""
    taken = kept(SET, {}, "tourism", there)
    held = dict(has_layers_to_filter=True, has_geometric_predicates=True, has_buffer_value=True, **taken)
    again = dict(SET, layers_to_filter=["roads", "rivers"], buffer_value=300.0)
    assert kept(again, held, "tourism", there) == {}, "nothing said of what it took: all its own, as a project read"
    assert kept(again, held, "tourism", there, carried=taken) == dict(layers_to_filter=["roads", "rivers"],
                                                                      buffer_value=300.0)
    # Its distance set for that layer since: its own, the rest follows; the order of a list says nothing
    own = dict(held, buffer_value=75.0, layers_to_filter=list(reversed(held["layers_to_filter"])))
    assert kept(again, own, "tourism", there, carried=taken) == dict(layers_to_filter=["roads", "rivers"])
    assert kept(SET, held, "tourism", there, carried=taken) == {}  # what FILTERING shows already


def test_layers_to_filter_that_are_all_gone_are_none_of_its_own():
    lost = dict(has_layers_to_filter=True, layers_to_filter=["gone"])
    assert kept(SET, lost, "tourism", there) == dict(layers_to_filter=["roads", "plots", "shops"],
                                                     geometric_predicates=["Intersect"], buffer_value=150.0)
