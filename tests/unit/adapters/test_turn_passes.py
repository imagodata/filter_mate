# -*- coding: utf-8 -*-
"""The passes of the panels in the steps of a turn of the agent (``adapters/agent/turn_passes.py``): « back to before
this step » finds the layers and the panels as the passes of the steps kept left them (follow-ups of #188)."""
import importlib
import random
import types

import pytest

from .test_agent_turn_lifecycle import (  # noqa: F401 - checkpoint_module, packages and settling are fixtures
    _PKG, Layer, Project, Timer, _load, _module, checkpoint_module, packages, settling,
)

pytestmark = pytest.mark.unit


class State:
    """The filter of a layer."""

    def __init__(self, subset):
        self.subset = subset

    def same_state(self, other):
        return self.subset == other.subset

    def __repr__(self):
        return f"<{self.subset}>"


@pytest.fixture
def passes(monkeypatch, packages):  # noqa: F811
    module = _load(monkeypatch, "adapters.agent.turn_passes", "adapters/agent/turn_passes.py")
    module.model_ = importlib.import_module(f"{_PKG}.core.modules.model")
    module.plan_ = importlib.import_module(f"{_PKG}.core.modules.apply_plan")
    return module


def _row(name, layer="L", low=4):
    return {"id": name, "kind": "range", "title": "n", "layer_id": layer, "layer_name": layer, "field": "n", "low": low,
            "high": 10, "minimum": 0, "maximum": 10, "integer": True}


def _panel(passes, name, *rows, title="", applied=None, of=None):
    """A panel of ``rows``; ``applied``: the layers it filters, for its rows, or for those of the panel ``of``."""
    panel = {"id": name, "title": title or name, "icon": "", "place": "bottom", "rows": list(rows), "auto": True,
             "applied": {layer: {"print": f"print of {low}", "conditions": [f"n >= {low}"]}
                         for layer, low in (applied or {}).items()}}
    panel["applied_settings"] = passes.plan_.settings(of or panel)
    return panel


def _text(passes, *panels):
    text = passes.model_.dumps(list(panels))
    assert len(passes.model_.parse(text)[0]) == len(panels), "each is a panel the project can hold"
    return text


def _modules(before, after):
    return ("modules", "", before, after)


def _read(passes, text):
    return {panel["id"]: panel for panel in passes.model_.parse(text)[0]}


@pytest.fixture
def removed(passes):
    """A range removed from m1 by the first step; its pass took « n >= 4 » back from the layer L."""
    full = _panel(passes, "m1", _row("m1.w1"), applied={"L": 4})
    left = _panel(passes, "m1", applied={"L": 4}, of=full)  # the widget gone, its condition still applied
    over = _panel(passes, "m1")
    return types.SimpleNamespace(full=full, left=left, over=over, was=State("n >= 4"), now=State(""))


def test_a_pass_counts_for_the_step_that_asked_it(passes, removed):
    """The step after it renamed the panel: going back to before that one keeps the widget away, and its filter too."""
    renamed, done = dict(removed.left, title="New"), dict(removed.over, title="New")
    texts = [_text(passes, panel) for panel in (removed.full, removed.left, renamed, done)]
    steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("rename", {"L": removed.was})],
        [(_modules(texts[0], texts[1]),), (("style", "L", "a", "b"), _modules(texts[1], texts[2]))],
        texts[2], texts[3], {"L": removed.was}, {"L": removed.now})
    assert [states["L"] for _label, states in steps] == [removed.was, removed.now]
    first, (style, second) = effects[0][0], effects[1]
    assert style == ("style", "L", "a", "b")
    assert _read(passes, first[2]) == _read(passes, texts[0]), "before the first step: as it was"
    after = _read(passes, first[3])["m1"]
    assert (after["title"], after["applied"], after["applied_settings"]) == ("m1", {}, removed.over["applied_settings"])
    assert _read(passes, second[2]) == _read(passes, first[3])
    assert _read(passes, second[3]) == _read(passes, texts[3]), "after the last step: as the turn left it"


def test_a_pass_asked_by_the_last_step_stays_there(passes, removed):
    texts = [_text(passes, panel) for panel in (removed.full, removed.left, removed.over)]
    steps, effects = passes.in_their_steps(
        [("style", {"L": removed.was}), ("remove", {"L": removed.was})], [(), (_modules(texts[0], texts[1]),)],
        texts[1], texts[2], {"L": removed.was}, {"L": removed.now})
    assert [states["L"] for _label, states in steps] == [removed.was, removed.was]
    assert effects[0] == () and _read(passes, effects[1][0][3]) == _read(passes, texts[2])
    assert _read(passes, effects[1][0][2]) == _read(passes, texts[0])


def test_the_passes_of_two_panels_go_each_with_its_step(passes, removed):
    """Both filter K too, which neither pass changes: it does not tie them."""
    def panel(name, layer, ticked, held):
        rows = [_row(f"{name}.w1", "K"), _row(f"{name}.w2", layer)][:1 + ticked]
        return _panel(passes, name, *rows, applied=dict.fromkeys(held, 4),
                      of=None if ticked or held == "K" else panel(name, layer, True, held))
    texts = [_text(passes, panel("m1", "L", *one), panel("m2", "M", *two)) for one, two in (
        ((True, "KL"), (True, "KM")), ((False, "KL"), (True, "KM")), ((False, "KL"), (False, "KM")),
        ((False, "K"), (False, "K")))]
    held = {"L": removed.was, "M": removed.was, "K": State("x")}
    steps, effects = passes.in_their_steps(
        [("one", dict(held)), ("two", dict(held)), ("three", dict(held))],
        [(_modules(texts[0], texts[1]),), (_modules(texts[1], texts[2]),), ()],
        texts[2], texts[3], held, {"L": removed.now, "M": removed.now, "K": State("x")})
    assert [(states["L"].subset, states["M"].subset, states["K"].subset) for _label, states in steps] == [
        ("n >= 4", "n >= 4", "x"), ("", "n >= 4", "x"), ("", "", "x")]
    between = _read(passes, effects[0][0][3])
    assert list(between["m1"]["applied"]) == ["K"] and sorted(between["m2"]["applied"]) == ["K", "M"]
    assert _read(passes, effects[1][0][2]) == between


def test_a_panel_two_steps_changed_has_its_pass_at_the_second(passes, removed):
    full = _panel(passes, "m1", _row("m1.w1"), _row("m1.w2", low=6), applied={"L": 4})
    one, none = (_panel(passes, "m1", *rows, applied={"L": 4}, of=full) for rows in ([_row("m1.w2", low=6)], []))
    texts = [_text(passes, panel) for panel in (full, one, none, removed.over)]
    steps, effects = passes.in_their_steps(
        [("one", {"L": removed.was}), ("two", {"L": removed.was})],
        [(_modules(texts[0], texts[1]),), (_modules(texts[1], texts[2]),)],
        texts[2], texts[3], {"L": removed.was}, {"L": removed.now})
    assert steps[1][1]["L"] is removed.was
    assert list(_read(passes, effects[1][0][2])["m1"]["applied"]) == ["L"]  # it still owes a pass there


def test_filter_directly_turned_on_asks_the_pass_of_what_waited(passes, removed):
    waits = _panel(passes, "m1", _row("m1.w1"), of=removed.over)
    texts = [_text(passes, panel) for panel in (waits, removed.full)]
    steps, effects = passes.in_their_steps(
        [("on", {"L": State("")}), ("style", {"L": State("")})], [(("direct", "", False, True),), ()],
        texts[0], texts[1], {"L": State("")}, {"L": State("n >= 4")})
    assert [states["L"].subset for _label, states in steps] == ["", "n >= 4"]
    assert effects[1] == () and effects[0][0][0] == "direct"
    assert [_read(passes, text) for text in effects[0][1][2:]] == [_read(passes, text) for text in texts]


@pytest.mark.parametrize("late", [{"L": State("n >= 4 AND x")}, {}])
def test_a_layer_a_later_step_changed_too_stays_as_it_was_recorded(passes, removed, late):
    """And what its panel holds with it: the pass goes to the last step."""
    texts = [_text(passes, panel) for panel in (removed.full, removed.left, removed.over)]
    steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("filter", {"L": removed.was}), ("style", late)],
        [(_modules(texts[0], texts[1]),), (), ()], texts[1], texts[2], {"L": State("n >= 4 AND x")}, {"L": State("x")})
    assert steps[1][1]["L"] is removed.was and steps[2][1] == late
    assert effects[1] == () and [list(_read(passes, text)["m1"]["applied"]) for text in (
        effects[0][0][3], effects[2][0][2], effects[2][0][3])] == [["L"], ["L"], []]


def test_what_no_panel_holds_stays_with_the_last_step(passes, removed):
    text = _text(passes, removed.over)
    given = [("a", {"L": removed.was}), ("b", {"L": removed.was})], [(), ()]
    steps, effects = passes.in_their_steps(*given, text, text, {"L": removed.was, "K": State("x")},
                                           {"L": removed.now, "K": State("y"), "new": State("z")})
    assert steps[1][1]["L"] is removed.was and effects == [(), ()]
    assert given[0][1][1]["L"] is removed.was, "what is given is not changed"


def test_a_condition_a_panel_gives_back_and_another_one_takes_has_no_step_without_a_panel(passes, removed):
    """The layer ends as it began, so the passes of the two panels were not tied (own check of the follow-ups)."""
    empty = _panel(passes, "m2")
    asks, takes = (_panel(passes, "m2", _row("m2.w1"), **more) for more in ({"of": empty}, {"applied": {"L": 4}}))
    texts = [_text(passes, *panels) for panels in (
        (removed.full, empty), (removed.left, empty), (removed.left, asks), (removed.over, takes))]
    steps, effects = passes.in_their_steps(
        [("one", {"L": removed.was}), ("two", {"L": removed.was})],
        [(_modules(texts[0], texts[1]),), (_modules(texts[1], texts[2]),)],
        texts[2], texts[3], {"L": removed.was}, {"L": State("n >= 4")})
    assert steps[1][1]["L"].subset == "n >= 4"
    assert [list(panel["applied"]) for panel in _read(passes, effects[1][0][2]).values()] == [["L"], []]
    assert _read(passes, effects[1][0][3]) == _read(passes, texts[3])


def test_passes_tied_by_one_layer_then_by_another_one_go_at_one_step(passes):
    """m1 and m2 write L, m2 and m3 write M: the last step of m3 is that of the three."""
    def three(rows, applied, of=(None,) * 3):
        return [_panel(passes, f"m{number}", *(_row(f"m{number}.w{ord(layer)}", layer) for layer in layers if rows),
                       applied=dict.fromkeys(layers, 4) if applied else {}, of=of[number - 1])
                for number, layers in enumerate(("L", "LM", "M"), 1)]
    full, over = three(True, True), three(False, False)
    left = three(False, True, full)
    made = [_text(passes, *left[:count], *full[count:]) for count in (0, 2, 3)]
    held, final = dict.fromkeys("LM", State("n >= 4")), dict.fromkeys("LM", State(""))
    steps, effects = passes.in_their_steps(
        [(name, dict(held)) for name in ("one", "two", "three")],
        [(_modules(*made[:2]),), (_modules(*made[1:]),), ()], made[2], _text(passes, *over), held, final)
    assert [(states["L"].subset, states["M"].subset) for _label, states in steps] == [("n >= 4",) * 2] * 2 + [("",) * 2]
    assert [[list(panel["applied"]) for panel in _read(passes, text).values()] for text in effects[1][0][2:]] == [
        [["L"], ["L", "M"], ["M"]], [[], [], []]]


def test_filter_directly_turned_off_asks_no_pass(passes, removed):
    texts = [_text(passes, panel) for panel in (removed.full, removed.left, removed.over)]
    steps, _effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("off", {"L": removed.was})],
        [(_modules(texts[0], texts[1]),), (("direct", "", True, False),)],
        texts[1], texts[2], {"L": removed.was}, {"L": removed.now})
    assert steps[1][1]["L"].subset == ""


def test_the_pass_of_filter_directly_begins_with_the_panels_that_step_left(passes, removed):
    """The step after it renamed the panel: going back to before that one keeps the name it had."""
    waits = _panel(passes, "m1", _row("m1.w1"), of=removed.over)
    texts = [_text(passes, dict(panel, title=title)) for panel, title in (
        (waits, "m1"), (waits, "New"), (removed.full, "New"))]
    _steps, effects = passes.in_their_steps(
        [("on", {"L": removed.now}), ("rename", {"L": removed.now})],
        [(("direct", "", False, True),), (_modules(texts[0], texts[1]),)],
        texts[1], texts[2], {"L": removed.now}, {"L": removed.was})
    begun, ended, renamed, done = [_read(passes, text)["m1"] for effect in (effects[0][1], effects[1][0])
                                   for text in effect[2:]]
    assert [panel["title"] for panel in (begun, ended, renamed, done)] == ["m1", "m1", "m1", "New"]
    assert begun["applied"] == {} and ended == renamed and list(done["applied"]) == ["L"]


def test_a_pass_no_step_asked_is_held_by_the_last_one_though_it_changed_no_panel(passes, removed):
    """The layer had its filter back, the panel did not: the condition stayed with no panel to take it back."""
    texts = [_text(passes, panel) for panel in (removed.left, removed.over)]
    steps, effects = passes.in_their_steps(
        [("a", {"L": removed.was}), ("b", {"L": removed.was})], [(), (("style", "L", "a", "b"),)], *texts,
        {"L": removed.was}, {"L": removed.now})
    assert steps[1][1]["L"] is removed.was and effects[0] == ()
    assert effects[1][0][0] == "style" and [_read(passes, text) for text in effects[1][1][2:]] == [
        _read(passes, text) for text in texts]


def test_a_panel_that_follows_another_one_goes_with_it(passes, removed):
    """What it asks did not change: it filters again for what the other one keeps now."""
    mate, again = (_panel(passes, "m2", _row("m2.w1", "M"), applied={"M": low}) for low in (4, 5))
    texts = [_text(passes, *panels) for panels in (
        (removed.full, mate), (removed.left, mate), (removed.over, again))]
    steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was, "M": State("n >= 4")}), ("style", {"L": removed.was, "M": State("n >= 4")})],
        [(_modules(texts[0], texts[1]),), ()], texts[1], texts[2],
        {"L": removed.was, "M": State("n >= 4")}, {"L": removed.now, "M": State("n >= 5")})
    assert steps[1][1]["M"].subset == "n >= 5" and effects[1] == ()
    assert _read(passes, effects[0][0][3]) == _read(passes, texts[2])


def test_a_panel_that_follows_goes_with_the_one_it_follows_not_with_a_later_one(passes, removed):
    """Its layer kept the neighbours of the former choice before the step of a panel it has nothing to do with."""
    around = {"id": "m2.w1", "kind": "spatial", "title": "Around", "layer_id": "L", "layer_name": "L", "field": "",
              "key": "id", "predicates": ["intersects"], "distance": 0, "layers": [], "filter_source": False,
              "chosen": [7], "targets": [{"layer_id": "M", "layer_name": "M", "distance": 0}]}
    full = _panel(passes, "m1", _row("m1.w1"), _row("m1.w2", low=6), applied={"L": 4})
    left = _panel(passes, "m1", _row("m1.w2", low=6), applied={"L": 4}, of=full)
    over = _panel(passes, "m1", _row("m1.w2", low=6), applied={"L": 6})
    mate, again = (_panel(passes, "m2", around, applied={"M": low}) for low in (4, 5))
    assert passes.follows(mate["rows"], left["rows"]) and _read(passes, _text(passes, mate))["m2"]["rows"]
    other, asks, done = (_panel(passes, "m3", _row("m3.w1", "K", low), applied={"K": held}) for low, held in (
        (4, 4), (7, 4), (7, 7)))
    texts = [_text(passes, *panels) for panels in (
        (full, mate, other), (left, mate, other), (left, mate, asks), (over, again, done))]
    held, final = ({layer: State(f"n >= {low}") for layer, low in zip("LMK", lows)} for lows in ((4, 4, 4), (6, 5, 7)))
    steps, effects = passes.in_their_steps(
        [("leader", dict(held)), ("unrelated", dict(held))],
        [(_modules(*texts[:2]),), (_modules(*texts[1:3]),)], *texts[2:], held, final)
    assert [steps[1][1][layer].subset for layer in "LMK"] == ["n >= 6", "n >= 5", "n >= 4"]
    between = _read(passes, effects[1][0][2])
    assert [between[name]["applied"] for name in ("m1", "m2", "m3")] == [
        _read(passes, texts[3])[name]["applied"] for name in ("m1", "m2")] + [other["applied"]]


@pytest.mark.parametrize("gone", [True, False])
def test_the_pass_of_a_layer_the_turn_removed_or_added_stays_with_the_last_step(passes, removed, gone):
    """Removed: going back gives it with the filter of then, which no panel said it held any more (second review)."""
    first, then = (removed.left, removed.over) if gone else (
        _panel(passes, "m1", _row("m1.w1"), of=removed.over), removed.full)
    begun = removed.full if gone else removed.over
    texts = [_text(passes, dict(panel, title=title)) for panel, title in (
        (begun, "m1"), (first, "m1"), (first, "New"), (then, "New"))]
    states = [{"L": removed.was}, {"L": removed.was}, {}] if gone else [{}, {}, {}]
    _steps, effects = passes.in_their_steps(
        list(zip(("widget", "layer", "rename"), states)),
        [(_modules(*texts[:2]),), (("removed" if gone else "added", "L", "def", (), "L"),),
         (_modules(texts[1], texts[3]),)], *texts[2:], {}, {})
    assert effects[2][0][1:] == ("", texts[1], texts[3]) and effects[0][0][3] == texts[1]


def test_a_layer_cleared_then_written_back_by_a_pass_is_as_its_panel_says(passes):
    """The pass left what m1 says of L as it was: the layer stayed cleared before the last step."""
    kept, was, new = _row("m1.w1"), _row("m1.w2", "M"), _row("m1.w2", "M", 6)
    full = _panel(passes, "m1", kept, was, applied={"L": 4, "M": 4})
    asks = _panel(passes, "m1", kept, new, applied={"L": 4, "M": 4}, of=full)
    texts = [_text(passes, dict(panel, title=title)) for panel, title in (
        (full, "m1"), (asks, "m1"), (asks, "New"), (_panel(passes, "m1", kept, new, applied={"L": 4, "M": 6}), "New"))]
    four, none = State("n >= 4"), State("")
    steps, _effects = passes.in_their_steps(
        [("clear", {"L": four, "M": four}), ("widget", {"L": none, "M": four}), ("rename", {"L": none, "M": four})],
        [(), (_modules(*texts[:2]),), (_modules(texts[1], texts[3]),)], *texts[2:], {"L": none, "M": four},
        {"L": four, "M": State("n >= 6")})
    assert [(states["L"].subset, states["M"].subset) for _label, states in steps] == [
        ("n >= 4", "n >= 4"), ("", "n >= 4"), ("n >= 4", "n >= 6")]


def test_the_rows_a_pass_writes_go_with_it(passes, removed):
    """A key no longer proposed is unticked by the pass: the panel was taken for changed by the user."""
    rows = [_row("m1.w1"), _row("m1.w2", "M")]
    full = _panel(passes, "m1", *rows, applied={"L": 4, "M": 4})
    left = _panel(passes, "m1", rows[1], applied={"L": 4, "M": 4}, of=full)
    over = _panel(passes, "m1", dict(rows[1], low=6), applied={"M": 6})
    del over["applied_settings"]  # as a pass that could not say them
    renamed, done = dict(left, title="New"), dict(over, title="New")
    texts, held = [_text(passes, panel) for panel in (full, left, renamed, done)], {"L": removed.was, "M": removed.was}
    _steps, effects = passes.in_their_steps(
        [("remove", dict(held)), ("rename", dict(held))], [(_modules(*texts[:2]),), (_modules(texts[1], texts[3]),)],
        *texts[2:], held, {"L": removed.now, "M": State("n >= 6")})
    assert _read(passes, effects[1][0][3]) == _read(passes, texts[3])
    assert _read(passes, effects[1][0][2]) == _read(passes, effects[0][0][3]) == _read(passes, _text(passes, over))


def test_a_row_a_later_step_wrote_is_not_brought_to_the_steps_before(passes, removed):
    """Only its title: the panel asks nothing more, and its pass was asked by the first step."""
    rows = [_row("m1.w1"), _row("m1.w2", "M")]
    full = _panel(passes, "m1", *rows, applied={"L": 4, "M": 4})
    left = _panel(passes, "m1", rows[1], applied={"L": 4, "M": 4}, of=full)
    titled = dict(left, rows=[dict(rows[1], title="New")])
    done = _panel(passes, "m1", *titled["rows"], applied={"M": 4})
    texts = [_text(passes, panel) for panel in (full, left, titled, done)]
    _steps, effects = passes.in_their_steps(
        [("remove", {}), ("title", {})], [(_modules(*texts[:2]),), (_modules(texts[1], texts[3]),)], *texts[2:], {}, {})
    assert [_read(passes, text)["m1"]["rows"][0]["title"] for text in effects[1][0][2:]] == ["n", "New"]
    assert list(_read(passes, effects[1][0][2])["m1"]["applied"]) == ["M"]


def test_a_pass_that_wrote_but_a_row_counts_too(passes, removed):
    """And a step whose recorder saw nothing but the passes of another one says nothing of the panels."""
    one = _panel(passes, "m1", _row("m1.w1"), applied={"L": 4})
    two = _panel(passes, "m1", _row("m1.w1", low=6), applied={"L": 4}, of=one)
    texts = [_text(passes, panel) for panel in (one, two)]
    given = [("on", {}), ("move", {})], [(("direct", "", False, True),), (_modules(*texts),)]
    steps, effects = passes.in_their_steps(*given, *texts, {}, {})
    lows = [_read(passes, text)["m1"]["rows"][0]["low"] for text in effects[0][1][2:]]
    assert effects[1] == () and lows == [4, 6]
    assert steps[0][1] is not given[0][0][1], "what is given is not changed"


def _undone(passes, steps, effects, now, final, back):
    """The layers and the panels before the step ``back``, as ``TurnCheckpoint.undo_to_step`` puts them back."""
    layers, panels = dict(final), _read(passes, now)
    for _label, states in reversed(steps[back:]):
        layers.update(states)
    for effect in reversed([effect for done in effects[back:] for effect in done]):
        before, after = _read(passes, effect[2]), _read(passes, effect[3])
        for name in {*before, *after}:
            if before.get(name) != after.get(name):
                assert panels.get(name) == after.get(name), "taken for changed by the user"
                panels.pop(name, None)
                if name in before:
                    panels[name] = before[name]
    return layers, panels


@pytest.mark.parametrize("seed", range(60))
def test_before_any_step_each_filter_is_that_of_a_panel(passes, seed):
    """Turns drawn at random, two or three panels on two layers (review of the follow-ups of #188): with two panels on
    one layer, a panel lost what it held and its condition stayed on the layer for good."""
    draw = random.Random(seed)
    lows = iter(range(1, 100))

    def held(rows):
        return {layer: [f"{name} >= {low}" for name, (at, low) in sorted(rows.items()) if at == layer] for layer in "LM"
                if any(at == layer for at, _low in rows.values())}
    panels = {f"m{number}": {"title": "", "rows": {f"m{number}.w{row}": (draw.choice("LM"), next(lows))
                                                   for row in range(1, draw.randint(2, 3))}}
              for number in range(1, draw.randint(3, 4))}
    for panel in panels.values():
        panel["applied"], panel["print"] = held(panel["rows"]), dict(panel["rows"])
    free = []

    def text():
        made = []
        for name, panel in panels.items():
            tab = _panel(passes, name, *(_row(row, *at) for row, at in panel["rows"].items()), title=panel["title"],
                         of=_panel(passes, name, *(_row(row, *at) for row, at in panel["print"].items())))
            tab["applied"] = {layer: {"print": "p", "conditions": parts} for layer, parts in panel["applied"].items()}
            made.append(tab)
        return _text(passes, *made)

    def layers():
        return {layer: State(" AND ".join(sorted([part for panel in panels.values() for part in
                                                  panel["applied"].get(layer, ())]
                                                 + [part for at, part in free if at == layer]))) for layer in "LM"}
    steps, effects, asked = [], [], []
    for number in range(draw.randint(2, 4)):
        steps.append((str(number), layers()))
        before, tool = text(), draw.choice(["remove", "change", "rename", "delete", "filter", "style"])
        name = draw.choice(sorted(panels) or [""])
        if tool == "filter":
            free.append((draw.choice("LM"), f"free {number}"))
        elif tool == "style" or not name:
            pass
        elif tool == "rename":
            panels[name]["title"] = f"T{number}"
        elif tool == "delete":
            del panels[name]
        elif panels[name]["rows"]:
            row = draw.choice(sorted(panels[name]["rows"]))
            at, _low = panels[name]["rows"].pop(row)
            if tool == "change":
                panels[name]["rows"][row] = (at, next(lows))
            asked.append(name)
        after = text()
        effects.append(((_modules(before, after)),) if after != before else ())
    start, was = text(), layers()
    for name in asked:
        if name in panels:
            panels[name]["applied"], panels[name]["print"] = held(panels[name]["rows"]), dict(panels[name]["rows"])
    end = text()
    if effects[-1]:  # its recorder saw the passes run
        effects[-1] = (_modules(effects[-1][0][2], end),)
    placed, told = passes.in_their_steps(steps, effects, start, end, was, layers())
    for back in range(len(steps)):
        filters, there = _undone(passes, placed, told, end, layers(), back)
        for layer, state in filters.items():
            parts = [part for part in state.subset.split(" AND ") if part and not part.startswith("free")]
            assert sorted(parts) == sorted(part for panel in there.values() for part in
                                           panel["applied"].get(layer, {}).get("conditions", ())), (back, layer)


@pytest.fixture
def turn(monkeypatch, passes, settling, checkpoint_module):  # noqa: F811
    """A turn whose panels are ``store.panels``: a step notes what it did to them, as the recorder of effects does."""
    store = types.SimpleNamespace(panels=[])
    _module(monkeypatch, ".adapters.modules")
    _module(monkeypatch, ".adapters.modules.store", read_modules=lambda project=None: store.panels)

    class Recorder:
        def __init__(self, settings=True):
            self.before = None

        def before_call(self, call, step=0):
            if call.name in checkpoint_module.MODULE_TOOLS and self.before is None:
                self.before = passes.model_.dumps(store.panels)

        def after_call(self):
            pass

        def finish(self):
            after = passes.model_.dumps(store.panels)
            return () if self.before in (None, after) else (_modules(self.before, after),)
    monkeypatch.setattr(checkpoint_module, "EffectsRecorder", Recorder)
    return types.SimpleNamespace(checkpoint=checkpoint_module.TurnCheckpoint(), store=store, panels=settling[1],
                                 layer=checkpoint_module._test_holder.project.mapLayer("roads"),
                                 history=checkpoint_module._test_service.history, key=checkpoint_module.HISTORY_KEY)


def _call(turn, name):
    turn.checkpoint.begin(types.SimpleNamespace(name=name, arguments={}))


def _over(turn, panel, subset):
    """The end of the turn: the pass writes ``panel`` and ``subset``."""
    ended = []
    turn.checkpoint.settle(lambda: ended.append(True))
    turn.store.panels, turn.layer.subset = [panel], subset
    turn.panels.pending = False
    Timer.made[-1].tick()
    assert ended == [True]
    turn.checkpoint.commit()
    return turn.history.peek_undo(turn.key)


def _on_roads(passes, *rows, **more):
    return _panel(passes, "m1", *rows, **more)


def test_a_turn_records_its_passes_with_the_step_that_asked_them(turn, passes):
    full = _on_roads(passes, _row("m1.w1", "roads"), applied={"roads": 4})
    left = _on_roads(passes, applied={"roads": 4}, of=full)
    turn.store.panels, turn.layer.subset = [full], "n >= 4"
    _call(turn, "set_widget")
    turn.store.panels = [left]
    _call(turn, "set_layer_style")
    _call(turn, "set_module")
    turn.store.panels = [dict(left, title="New")]
    operation = _over(turn, dict(_on_roads(passes), title="New"), "")
    assert [(label, [state.subset for state in states]) for label, states in operation.steps] == [
        ("set_widget", ["n >= 4"]), ("set_module", [])]  # the style changed nothing here
    (first,), (second,) = operation.step_effects
    assert _read(passes, first[3])["m1"]["applied"] == {} == _read(passes, second[2])["m1"]["applied"]
    assert [change[0].subset for change in operation.changes] == ["n >= 4"]
    assert turn.checkpoint._passes_from is None


def test_a_turn_of_one_step_keeps_its_passes(turn, passes):
    full = _on_roads(passes, _row("m1.w1", "roads"), applied={"roads": 4})
    turn.store.panels, turn.layer.subset = [full], "n >= 4"
    _call(turn, "set_widget")
    turn.store.panels = [_on_roads(passes, applied={"roads": 4}, of=full)]
    operation = _over(turn, _on_roads(passes), "")
    assert operation.steps == () and [change[0].subset for change in operation.changes] == ["n >= 4"]


def test_passes_that_cannot_be_placed_never_keep_the_turn_from_being_recorded(turn, passes, monkeypatch):
    full = _on_roads(passes, _row("m1.w1", "roads"), applied={"roads": 4})
    turn.store.panels, turn.layer.subset = [full], "n >= 4"
    _call(turn, "set_widget")
    turn.store.panels = [_on_roads(passes, applied={"roads": 4}, of=full)]
    _call(turn, "set_layer_style")

    def broken(*_args):
        raise ValueError("broken")
    monkeypatch.setattr(passes, "in_their_steps", broken)
    operation = _over(turn, _on_roads(passes), "")
    assert [label for label, _states in operation.steps] == ["set_widget", "set_layer_style"]  # as before


def test_where_the_passes_of_a_turn_began_never_goes_to_the_next_one(turn, passes):
    turn.checkpoint._passes_from = ("panels of a turn that could not be recorded", {})
    _call(turn, "set_widget")
    assert turn.checkpoint._passes_from is None


def test_a_turn_discarded_forgets_where_its_passes_began(turn, passes):
    turn.store.panels = [_on_roads(passes)]
    _call(turn, "set_widget")
    _call(turn, "set_widget")
    turn.checkpoint.settle(lambda: None)
    assert turn.checkpoint._passes_from is not None
    turn.checkpoint.discard()
    assert turn.checkpoint._passes_from is None


def _held(passes, *panels):
    """Each as the project holds it, once written and read again."""
    return [passes.model_.parse(_text(passes, panel))[0][0] for panel in panels]


def test_what_the_user_makes_while_a_zoom_runs_goes_with_the_step_before(turn, passes):
    """No step wrote the panels then: the one before leaves theirs to the user, and the zoom is no step of the turn."""
    one, two, other, mine = _held(passes, *(
        _on_roads(passes, _row("m1.w1", "roads"), title=title) for title in ("A", "A2", "A3")), _panel(passes, "m2"))
    turn.store.panels = [one]
    _call(turn, "set_module")
    turn.store.panels = [two]
    _call(turn, "zoom_to")
    turn.store.panels = [two, mine]
    _call(turn, "set_module")
    turn.store.panels = [other, mine]
    turn.checkpoint.commit()
    operation = turn.history.peek_undo(turn.key)
    (first,), (second,) = operation.step_effects
    assert [label for label, _states in operation.steps] == ["set_module", "set_module"]
    assert first == _modules(_text(passes, one), _text(passes, two))
    assert second == _modules(_text(passes, two, mine), _text(passes, other, mine))


def test_the_passes_a_zoom_saw_run_go_to_their_step_and_the_user_keeps_theirs(turn, passes):
    """The last step wrote no panel: the first one goes on until the passes, not with the panel made while they ran."""
    full = _on_roads(passes, _row("m1.w1", "roads"), applied={"roads": 4})
    full, left, over, mine = _held(passes, full, _on_roads(passes, applied={"roads": 4}, of=full), _on_roads(passes),
                                   _panel(passes, "m2"))
    turn.store.panels, turn.layer.subset = [full], "n >= 4"
    _call(turn, "set_widget")
    turn.store.panels = [left]
    _call(turn, "set_module")
    turn.store.panels = [dict(left, title="New")]
    _call(turn, "zoom_to")
    ended = []
    turn.checkpoint.settle(lambda: ended.append(True))
    turn.store.panels, turn.layer.subset = [dict(over, title="New"), mine], ""
    turn.panels.pending = False
    Timer.made[-1].tick()
    turn.checkpoint.commit()
    (first,), (second,) = turn.history.peek_undo(turn.key).step_effects
    assert ended and first == _modules(_text(passes, full), _text(passes, over))
    assert second == _modules(_text(passes, over), _text(passes, dict(over, title="New")))


def test_what_the_user_made_goes_with_the_step_before_when_the_last_one_is_left_with_nothing(passes, removed):
    """The last step saw the pass of another one run and the user rename a panel; it wrote nothing itself."""
    other, mine = (_panel(passes, "m2", title=title) for title in "BC")
    before, noted = _text(passes, removed.full, other), _text(passes, removed.left, other)
    after = _text(passes, removed.over, other)
    _steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("write", {"L": removed.was})],
        [(_modules(before, noted),), (_modules(noted, after),)],
        noted, _text(passes, removed.over, mine), {"L": removed.was}, {"L": removed.now})
    assert effects == [(_modules(before, after),), ()]


def test_a_pass_the_user_asked_stays_with_the_zoom_that_saw_it(turn, passes):
    """The step before goes on until the passes start, not until they are over."""
    full = _on_roads(passes, _row("m1.w1", "roads"), applied={"roads": 4})
    full, over = _held(passes, full, _on_roads(passes, _row("m1.w1", "roads"), of=full))
    turn.store.panels, turn.layer.subset = [full], "n >= 4"
    _call(turn, "set_module")
    turn.store.panels = [dict(full, title="New")]
    _call(turn, "zoom_to")
    (first,), (second,) = _over(turn, dict(over, title="New"), "").step_effects
    assert first == _modules(_text(passes, full), _text(passes, dict(full, title="New")))
    assert second == _modules(first[3], _text(passes, dict(over, title="New")))


def test_filter_directly_asks_a_pass_and_the_panel_changed_while_it_runs_is_the_users(passes, removed):
    """No step wrote a panel: the effect of the pass is added to the one that turned it on."""
    mine = dict(removed.over, title="Mine")
    noted, after = _text(passes, removed.left), _text(passes, mine)
    steps, effects = passes.in_their_steps(
        [("direct", {"L": removed.was}), ("zoom", {"L": removed.was})], [(("direct", "", False, True),), ()],
        noted, after, {"L": removed.was}, {"L": removed.now})
    assert steps[1][1]["L"] is removed.now and effects[1] == ()
    assert _read(passes, effects[0][1][3])["m1"] == _read(passes, _text(passes, removed.over))["m1"], "not its title"


def test_what_the_user_makes_of_a_panel_while_its_pass_runs_is_of_no_step(passes, removed):
    """The pass wrote a row too, and the user gave it a title: only what the pass applied goes with its step."""
    other = _row("m1.w2")
    before, left = (_panel(passes, "m1", *rows, applied={"L": 4}, of=removed.full) for rows in (
        (_row("m1.w1"), other), (other,)))
    texts = [_text(passes, panel) for panel in (before, left, _panel(passes, "m1", dict(other, title="Mine", low=6)))]
    steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("zoom", {"L": removed.was})], [(_modules(*texts[:2]),), ()],
        texts[1], texts[2], {"L": removed.was}, {"L": removed.now})
    panel = _read(passes, effects[0][0][3])["m1"]
    assert steps[1][1]["L"] is removed.now and panel["applied"] == {} and effects[1] == ()
    assert panel["rows"] == _read(passes, texts[1])["m1"]["rows"]


@pytest.mark.parametrize("mode", ["one", "several"])
def test_a_choice_made_while_the_passes_run_keeps_the_pass_with_its_step(passes, removed, mode):
    """« Several » is written with a key of its own, that the panels read again have not: taken for changed by the user,
    the panel left its pass to the last step."""
    kinds = importlib.import_module(f"{_PKG}.core.modules.kinds")
    mode = "" if mode == "one" else "multiple_selection"
    pick = dict(kinds.get("pick").make(dict(_row("m1.w2"), kind="pick"), key="id", mode=mode, chosen=[1]))
    full, left = (_panel(passes, "m1", pick, *rows, applied={"L": 4}, of=removed.full) for rows in (
        removed.full["rows"], ()))
    over = _panel(passes, "m1", dict(pick, chosen=[1, 2] if mode else [2]))
    texts = [_text(passes, panel) for panel in (full, left, over)]
    named = _text(passes, dict(left, title="New"))
    steps, effects = passes.in_their_steps(
        [("remove", {"L": removed.was}), ("rename", {"L": removed.was})],
        [(_modules(*texts[:2]),), (_modules(texts[1], _text(passes, dict(over, title="New"))),)],
        named, _text(passes, dict(over, title="New")), {"L": removed.was}, {"L": removed.now})
    assert steps[1][1]["L"] is removed.now and _read(passes, effects[0][0][3])["m1"]["applied"] == {}
