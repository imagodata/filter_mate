"""The buttons the margin of a duo shows, as the user chose them for the panel or for a kind of layer."""
import pytest

from core.modules import margin_tools as tools
from core.modules import model

pytestmark = pytest.mark.unit

FEATURES = ("zoom", "pick", "flash", "follow", "zone", "layer")


def test_no_choice_shows_every_button_the_layers_give():
    assert tools.shown(FEATURES, (tools.FEATURES,)) == FEATURES
    assert tools.shown(FEATURES, ()) == FEATURES


def test_the_choice_of_a_kind_hides_its_buttons_and_that_of_the_panel_wins():
    defaults = {tools.FEATURES: {"follow": False, "layer": False}}
    assert tools.shown(FEATURES, (tools.FEATURES,), None, defaults) == ("zoom", "pick", "flash", "zone")
    assert tools.shown(FEATURES, (tools.FEATURES,), {"layer": True, "flash": False}, defaults) == (
        "zoom", "pick", "zone", "layer")


def test_a_duo_of_two_kinds_shows_a_button_one_of_them_shows():
    defaults = {tools.FEATURES: {"zoom": False}, tools.RASTER: {"zone": False}}
    both = (tools.FEATURES, tools.RASTER)
    assert tools.shown(("zoom", "zone", "drop"), both, None, defaults) == ("zoom", "zone", "drop")
    defaults[tools.RASTER]["zoom"] = False
    assert tools.shown(("zoom", "zone", "drop"), both, None, defaults) == ("zone", "drop")


def test_one_button_always_shows():
    hidden = {name: False for name in FEATURES}
    assert tools.shown(FEATURES, (tools.FEATURES,), hidden) == ("zoom",)
    assert tools.shown(FEATURES, (tools.FEATURES,), None, {tools.FEATURES: hidden}) == ("zoom",)
    assert tools.shown((), (tools.FEATURES,), hidden) == ()


def test_a_button_of_a_later_version_comes_in_shown():
    assert tools.shown(("flash", "lasso"), (tools.FEATURES,), {"flash": False}) == ("lasso",)


def test_what_is_not_a_choice_is_dropped_when_read_and_refused_when_written():
    assert tools.clean({"zoom": False, "Zoom": False, "x" * 30: True, "pick": "no", 3: True}) == {"zoom": False}
    assert tools.clean("zoom") == tools.clean(None) == tools.clean([]) == {}
    for wrong in ({"zoom": "no"}, {"Zoom": True}, "zoom", [1]):
        with pytest.raises(tools.MarginError):
            tools.clean(wrong, strict=True)
    many = {f"b{chr(97 + index)}": True for index in range(20)}
    assert len(tools.clean(many)) == tools.MOST
    assert tools.toggled({"zoom": False}, "pick", False) == {"zoom": False, "pick": False}
    assert tools.toggled(None, "zoom", True) == {"zoom": True}


def test_each_kind_names_the_buttons_of_the_margin_in_its_order():
    order = ("zoom", "pick", "flash", "follow", "drop", "object", "alike", "zone", "cut", "layer")
    for kind in tools.KINDS:
        names = tools.OF_KIND[kind]
        assert list(names) == [name for name in order if name in names], kind


def test_the_first_buttons_of_a_panel_of_features_stand_where_those_of_exploring_do():
    """Going from the EXPLORING tab to a panel moves no button: Zoom, then what is chosen on the map, then what
    shows it (Identify, Flash), then Follow (asked on 21/12/2026)."""
    from core.domain import exploring_tools as rail
    mine, theirs = tools.OF_KIND[tools.FEATURES], rail.TOOLS[rail.VECTOR]
    assert [tools.AS_EXPLORING[name] for name in mine[:4]] == list(theirs[:4])
    assert set(tools.AS_EXPLORING) == set(mine[:4])
    # Zoom and Follow are the same buttons on both sides: one name, one icon, one word
    assert tools.SAME_AS_EXPLORING == ("zoom", "follow")
    assert all(tools.AS_EXPLORING[name] == name for name in tools.SAME_AS_EXPLORING)
    # The buttons only a panel has come after them
    assert mine[4:] == ("zone", "layer")
    # Zoom is first for every kind of layer, as on each rail of EXPLORING
    for kind, other in ((tools.FEATURES, rail.VECTOR), (tools.RASTER, rail.RASTER), (tools.CLOUD, rail.POINT_CLOUD)):
        assert tools.OF_KIND[kind][0] == rail.TOOLS[other][0] == "zoom", kind


# --- kept with the panel ------------------------------------------------------------------------------------------

def test_the_choice_of_the_panel_is_kept_read_back_and_copied():
    modules = model.with_module([], model.make_module([], "Places", place="top"))
    assert "margin" not in modules[0]
    modules = model.changed_module(modules, "m1", margin={"zoom": False, "flash": True})
    assert modules[0]["margin"] == {"zoom": False, "flash": True}
    read, _version = model.parse(model.dumps(modules))
    assert read[0]["margin"] == {"zoom": False, "flash": True}
    copied = model.copy_module(read, "m1", "Copy")
    assert copied["margin"] == {"zoom": False, "flash": True}
    forgotten = model.changed_module(read, "m1", margin={})
    assert "margin" not in forgotten[0]
    assert model.changed_module(read, "m1", title="Other")[0]["margin"] == {"zoom": False, "flash": True}


def test_a_choice_that_is_none_is_refused_when_written_and_dropped_when_read():
    modules = model.with_module([], model.make_module([], "Places"))
    with pytest.raises(model.ModuleError):
        model.changed_module(modules, "m1", margin={"zoom": "hidden"})
    with pytest.raises(model.ModuleError):
        model.with_module([], dict(modules[0], margin=["zoom"]))
    text = model.dumps([dict(modules[0], margin={"zoom": False})]).replace('"zoom": false', '"zoom": "no"')
    read, _version = model.parse(text)
    assert "margin" not in read[0]


def test_a_setting_names_the_buttons_it_hides_in_the_order_of_the_margin():
    assert tools.hidden_names(tools.FEATURES, " Layer; zoom|nothing ,zoom") == ("zoom", "layer")
    assert tools.hidden_names(tools.FEATURES, ["pick", "FLASH", 3, None]) == ("pick", "flash")
    assert tools.hidden_names(tools.CLOUD, "pick, flash") == ()  # a name of another kind hides nothing
    assert tools.hidden_names(tools.CLOUD, None) == tools.hidden_names(tools.CLOUD, 3) == tools.hidden_names("x", "zoom") == ()
    assert tools.choice_of_text(tools.RASTER, "alike, zoom") == {"zoom": False, "alike": False}
    assert tools.text_of_choice(tools.RASTER, {"alike": False, "zoom": False, "follow": True, "x": False}) == "zoom, alike"
    assert tools.text_of_choice(tools.RASTER, None) == ""


def test_the_text_of_a_choice_reads_back_as_the_choice_and_each_kind_has_its_setting():
    for kind in tools.KINDS:
        hidden = {name: False for name in tools.OF_KIND[kind][::2]}
        assert tools.choice_of_text(kind, tools.text_of_choice(kind, hidden)) == hidden
        assert tools.SETTING_PATHS[kind] == f"APP.DOCKWIDGET.MARGIN_TOOLS.{kind}_margin_hidden"


# --- set by the agent (set_module, ``margin``) ----------------------------------------------------------------------

def test_the_agent_names_the_buttons_it_shows_and_hides():
    assert tools.asked({"zoom": False, "cut": True}) == {"zoom": False, "cut": True} and tools.asked({}) == {}
    for wrong in ({"zoom": "no"}, {"lasso": True}, ["zoom"], None, "zoom", {3: True}):
        with pytest.raises(tools.MarginError, match="zoom, pick, flash, follow, zone, layer"):
            tools.asked(wrong)


def test_what_the_margin_shows_otherwise_than_asked_is_said():
    assert tools.unmet({"zoom": False, "pick": True}, FEATURES, ("pick", "flash")) == ""
    said = tools.unmet({"cut": True, "zoom": False}, FEATURES, ("zoom",))
    assert said == f"{tools.NO_BUTTON.format(names='cut')} {tools.LAST_BUTTON.format(names='zoom')}"
    assert tools.unmet({"cut": False}, FEATURES, FEATURES) == ""  # hidden where it is not: as asked
    assert "{" not in said + tools.NO_MARGIN
