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


def held_with(taken, **more):
    return dict(dict(has_layers_to_filter=True, has_geometric_predicates=True, has_buffer_value=True, **taken), **more)


def test_an_option_filtering_no_longer_uses_is_given_back_by_the_layer_that_took_it():
    """Third review of 20/12/2026: the distance turned off under the first panel, the layer that had taken it kept
    it, and Filter applied under the second panel a distance the user had just removed."""
    taken = kept(SET, {}, "tourism", there)
    held = held_with(taken)
    off = dict(SET, has_buffer_value=False, layers_to_filter=[])
    assert kept(off, held, "tourism", there, carried=taken) == dict(has_buffer_value=False,
                                                                    has_layers_to_filter=False)
    assert kept(off, held, "tourism", there) == {}, "nothing said of what it took: its own"
    assert kept(off, dict(held, buffer_value=75.0), "tourism", there, carried=taken) == dict(
        has_layers_to_filter=False), "a distance set for that layer since stays"
    # Given back, it is no longer taken: the next value FILTERING uses is taken as by a layer that has none
    given = held_with(taken, has_buffer_value=False, has_layers_to_filter=False)
    rest = {key: value for key, value in taken.items() if key == "geometric_predicates"}
    assert kept(SET, given, "tourism", there, carried=rest) == dict(layers_to_filter=["roads", "plots", "shops"],
                                                                    buffer_value=150.0)


def test_an_option_the_user_turned_off_for_the_layer_that_took_it_stays_off():
    """Third review of 20/12/2026: unchecked under the second panel, the distance it had taken was ticked again at
    each change of the panel above."""
    taken = kept(SET, {}, "tourism", there)
    off = held_with(taken, has_buffer_value=False, has_layers_to_filter=False)
    assert kept(SET, off, "tourism", there, carried=taken) == {}
    assert kept(dict(SET, buffer_value=300.0), off, "tourism", there, carried=taken) == {}
    assert set(kept(SET, off, "tourism", there)) == {"layers_to_filter", "buffer_value"}, "a layer that took nothing"


def test_a_layer_gone_from_the_list_a_layer_took_leaves_it_following():
    """Third review of 20/12/2026: one of the layers it had taken removed from the project, its list no longer read
    as the one it took, and was its own for the rest of the session."""
    taken = kept(SET, {}, "tourism", there)
    held = held_with(taken)
    left = lambda layer_id: layer_id not in ("gone", "plots")  # noqa: E731 - « plots » left the project
    again = dict(SET, layers_to_filter=["roads", "rivers"])
    assert kept(again, held, "tourism", left, carried=taken) == dict(layers_to_filter=["roads", "rivers"])
    none = lambda layer_id: layer_id == "rivers"  # noqa: E731 - every layer it took is gone: it has none
    assert kept(again, held, "tourism", none, carried=taken)["layers_to_filter"] == ["rivers"]


def test_a_raster_the_layer_lists_by_an_option_is_its_own():
    """Third review of 20/12/2026: read with the layers FILTERING gives to another layer (vector ones), a list of
    rasters was none, and was replaced."""
    vector = lambda layer_id: layer_id not in ("gone", "ortho")  # noqa: E731
    own = dict(has_layers_to_filter=True, layers_to_filter=["ortho"])
    assert "layers_to_filter" not in kept(SET, own, "tourism", vector, there=there)
    assert "layers_to_filter" in kept(SET, own, "tourism", vector), "read as FILTERING gives them: none"
    # Added to the list it took: its own from then on
    taken = kept(SET, {}, "tourism", vector)
    mixed = held_with(taken, layers_to_filter=taken["layers_to_filter"] + ["ortho"])
    again = dict(SET, layers_to_filter=["roads"])
    assert "layers_to_filter" not in kept(again, mixed, "tourism", vector, carried=taken, there=there)
    # FILTERING gives its vector layers only (a known limit)
    assert kept(dict(SET, layers_to_filter=["ortho", "roads"]), {}, "tourism", vector, there=there)[
        "layers_to_filter"] == ["roads"]


def test_a_distance_reads_the_same_as_an_integer():
    taken = dict(buffer_value=150)
    assert kept(dict(has_buffer_value=True, buffer_value=300.0), dict(has_buffer_value=True, buffer_value=150.0),
                "tourism", there, carried=taken) == dict(buffer_value=300.0)


def test_an_option_turned_off_stays_off_once_the_layers_it_took_left_the_project():
    """Fourth review of 20/12/2026: the list a layer took, turned off for it by the user, was ticked again with the
    list of FILTERING once every layer it had taken was gone."""
    taken = kept(SET, {}, "tourism", there)
    off = dict(has_layers_to_filter=False, layers_to_filter=list(taken["layers_to_filter"]))
    left = lambda layer_id: layer_id not in ("gone", "roads", "plots", "shops")  # noqa: E731
    again = dict(SET, layers_to_filter=["rivers"])
    assert "layers_to_filter" not in kept(again, off, "tourism", left, carried=taken)
    # Its box still on, with nothing left in it or no distance: nothing of its own, it takes that of FILTERING
    emptied = dict(has_layers_to_filter=True, layers_to_filter=["gone"])
    assert kept(SET, emptied, "tourism", there, carried=dict(layers_to_filter=["roads"]))["layers_to_filter"] == [
        "roads", "plots", "shops"]
    zero = dict(has_buffer_value=True, buffer_value=0.0)
    assert kept(dict(SET, buffer_value=300.0), zero, "tourism", there,
                carried=dict(buffer_value=150.0))["buffer_value"] == 300.0


def test_a_list_that_gives_nothing_to_the_layer_gives_back_the_one_it_took():
    """A list of FILTERING that holds the layer it goes to alone, or rasters alone, is no list to give: as for a
    box unticked, the layer no longer shows the one it took (fourth review of 20/12/2026: said, and kept so)."""
    taken, held = dict(layers_to_filter=["roads"]), dict(has_layers_to_filter=True, layers_to_filter=["roads"])
    alone = dict(has_layers_to_filter=True, layers_to_filter=["tourism"])
    assert kept(alone, held, "tourism", there, carried=taken) == dict(has_layers_to_filter=False)
    vector = lambda layer_id: layer_id not in ("gone", "ortho")  # noqa: E731
    rasters = dict(has_layers_to_filter=True, layers_to_filter=["ortho"])
    assert kept(rasters, held, "tourism", vector, carried=taken, there=there) == dict(has_layers_to_filter=False)
