# -*- coding: utf-8 -*-
"""The setup asked with cards, no model: the steps, what is ticked first, and the settings the answers ask."""
from __future__ import annotations

import pytest

from core.agent import setup_wizard as wizard
from core.agent.settings_reference import AGENT_SECTION, plan, read_settings


@pytest.fixture
def settings():
    return read_settings({})


@pytest.fixture
def values(settings):
    return {row.path: row.value for row in settings if row.path in wizard.PATHS}


def test_every_path_is_a_setting(values):
    assert set(wizard.PATHS) == set(values)


def test_the_choices_are_those_of_the_settings(settings):
    by_path = {row.path: row for row in settings}
    for path, keys in ((wizard.THEME, wizard.THEMES), (wizard.UI_PROFILE, wizard.PROFILES),
                       (wizard.LANGUAGE, wizard.LANGUAGES),
                       (wizard.RASTER_FORMAT, wizard.RASTER_FORMATS),
                       (wizard.POINT_CLOUD_FORMAT, wizard.POINT_CLOUD_FORMATS)):
        assert set(keys) <= set(by_path[path].choices), path


def test_the_size_values_fit_the_bounds(settings):
    rows = plan(settings, [{"path": path, "value": value} for size in wizard.SIZE_VALUES.values()
                           for path, value in size.items()], by_user=True)
    assert rows
    plan(settings, [{"path": path, "value": value} for kind in (wizard.WEB_VALUES, wizard.POSTGRES_VALUES)
                    for values in kind.values() for path, value in values.items()], by_user=True)


def test_answering_as_ticked_changes_nothing(values):
    answers, done = wizard.Answers(), []
    step = wizard.next_step(done, values, answers)
    while step is not None:
        questions = wizard.step_questions(step, values, wizard.ProjectFacts(), answers)
        answers.record(step, _as_ticked(questions))
        done.append(step)
        step = wizard.next_step(done, values, answers)
    assert done == list(wizard.STEPS)
    assert wizard.changes(values, answers) == []


def _as_ticked(questions, more=True):
    """The answers as the card opens, « More settings » ticked with ``more``."""
    chosen = {ask.key: [choice.key for choice in ask.choices if choice.selected] for ask in questions}
    if more and wizard.THEN in chosen:
        chosen[wizard.THEN] = [wizard.MORE]
    return chosen


def test_three_cards_are_enough_to_start(values):
    """The sections, the data, the layout, then the changes; the others with « More settings » (audit of 23/12/2026, A5)."""
    answers, done, asked = wizard.Answers(), [], []
    step = wizard.next_step(done, values, answers)
    while step is not None:
        questions = wizard.step_questions(step, values, wizard.ProjectFacts(), answers)
        asked.append([ask.key for ask in questions])
        answers.record(step, _as_ticked(questions, more=False))
        done.append(step)
        step = wizard.next_step(done, values, answers)
    assert done == list(wizard.FIRST) and asked == [["sections"], ["data", "size"], ["layout", "then"]]
    assert wizard.changes(values, answers) == []


def _answers_of(sections, data, size="keep", more=False):
    """What the first three cards were answered."""
    answers = wizard.Answers()
    answers.record(wizard.FEATURES, {"sections": sections})
    answers.record(wizard.DATA, {"data": data, "size": [size]})
    if more:
        answers.record(wizard.LAYOUT, {wizard.THEN: [wizard.MORE]})
    return answers


def test_sections_turned_off_skip_their_step(values):
    answers = _answers_of(["agent"], [], more=True)
    assert wizard.next_step([wizard.FEATURES], values, answers) == wizard.DATA
    assert wizard.next_step([wizard.FEATURES, wizard.DATA], values, answers) == wizard.LAYOUT
    assert wizard.next_step(wizard.FIRST, values, answers) == wizard.LOOK
    assert wizard.next_step([*wizard.FIRST, wizard.LOOK], values, answers) == wizard.EXPLORING
    assert wizard.next_step([*wizard.FIRST, wizard.LOOK, wizard.EXPLORING], values, answers) is None
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)}
    assert asked == {wizard.FILTERING_ON: False, wizard.EXPORTING_ON: False, wizard.RASTER_ON: False,
                     wizard.POINT_CLOUD_ON: False}


def test_the_user_may_turn_the_agent_off_a_model_may_not(settings, values):
    answers = _answers_of(["filtering", "exporting"], ["rasters", "point_clouds"])
    asked = wizard.changes(values, answers)
    assert asked == [{"path": wizard.AGENT_ON, "value": False}]
    assert wizard.AGENT_ON.startswith(AGENT_SECTION)
    with pytest.raises(ValueError):
        plan(settings, asked)
    rows = plan(settings, asked, by_user=True)
    assert rows[0]["before"] is True and rows[0]["after"] is False


def test_by_user_never_reaches_a_private_setting(settings):
    with pytest.raises(ValueError):
        plan(settings, [{"path": "APP.OPTIONS.CROSS_FILTER.pdal_path", "value": "/tmp/pdal"}], by_user=True)


def test_large_layers_with_web_services(values):
    answers = _answers_of(["filtering", "exporting", "agent"], ["rasters", "point_clouds", "web"], "large")
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)}
    assert asked[wizard.WFS_TIMEOUT] == 120
    assert wizard.PG_TIMEOUT not in asked  # PostgreSQL not ticked: its timeout is left as it is
    assert wizard.FILTERING_ON not in asked  # already on
    answers = _answers_of(["filtering", "exporting", "agent"], ["postgres"], "large")
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)}
    assert asked[wizard.PG_TIMEOUT] == 180.0 and wizard.WFS_TIMEOUT not in asked


def test_a_question_not_asked_changes_nothing(values):
    """Point clouds left out: their target switch and their export format are not asked, and stay."""
    answers = _answers_of(["filtering", "exporting", "agent"], ["rasters"])
    questions = wizard.step_questions(wizard.FILTERING, values, wizard.ProjectFacts(), answers)
    targets = [ask for ask in questions if ask.key == "targets"][0]
    assert [choice.key for choice in targets.choices] == ["rasters"]
    exporting = wizard.step_questions(wizard.EXPORTING, values, wizard.ProjectFacts(), answers)
    assert "point_cloud_format" not in [ask.key for ask in exporting]
    answers.record(wizard.FILTERING, {"after": ["zoom", "history", "hints", "auto"], "targets": []})
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)}
    assert asked == {wizard.POINT_CLOUD_ON: False, wizard.RASTER_TARGETS: False}


def test_a_value_set_elsewhere_is_offered_ticked(values):
    current = dict(values, **{wizard.LANGUAGE: "ja"})
    language = [ask for ask in wizard.step_questions(wizard.LOOK, current, wizard.ProjectFacts(), wizard.Answers())
                if ask.key == "language"][0]
    assert [choice.key for choice in language.choices if choice.selected] == ["ja"]


def test_the_project_ticks_its_kinds_of_data(values):
    facts = wizard.ProjectFacts(postgres=2, web=1)
    data = wizard.step_questions(wizard.DATA, values, facts, wizard.Answers())[0]
    assert {choice.key for choice in data.choices if choice.selected} == {"rasters", "point_clouds", "postgres", "web"}


def test_same_number_and_switch():
    assert wizard._same(60, 60.0)
    assert not wizard._same(True, 1)


def _answer_as_ticked(values):
    answers, done = wizard.Answers(), []
    step = wizard.next_step(done, values, answers)
    while step is not None:
        questions = wizard.step_questions(step, values, wizard.ProjectFacts(), answers)
        answers.record(step, _as_ticked(questions))
        done.append(step)
        step = wizard.next_step(done, values, answers)
    return answers


VALUES = [1, 0, None, "maybe", "true", "false", True, False, "", " Off ", 0.0, 2, "yes"]


@pytest.mark.parametrize("written", VALUES, ids=repr)
def test_answering_without_touching_changes_nothing_whatever_config_json_holds(values, written):
    """config.json edited by hand: a switch read as on by the plugin is ticked, one read as off is not, and the
    answers as ticked write nothing."""
    for path in wizard.SWITCHES:
        values[path] = written
    answers = _answer_as_ticked(values)
    assert wizard.changes(values, answers) == []
    for path, name in ((wizard.FILTERING_ON, "filtering"), (wizard.EXPORTING_ON, "exporting"),
                       (wizard.AGENT_ON, "agent")):
        assert (name in answers.get(wizard.FEATURES, "sections")) is wizard.read_switch(path, written)


def test_a_section_written_as_false_text_is_off(values):
    values[wizard.EXPORTING_ON] = "false"
    assert wizard.kept_sections(values, wizard.Answers()) == {"filtering", "agent"}
    assert wizard.changes(values, _answer_as_ticked(values)) == []


# --- the layout, asked by name (Classic, Hybrid, Separate panels: 23/12/2026) ---------------------------------------


def _layout(values, facts):
    """The choices of the layout question, and those ticked."""
    ask, then = wizard.step_questions(wizard.LAYOUT, values, facts, wizard.Answers())
    assert ask.key == "layout" and not ask.multi
    assert [(choice.key, choice.selected) for choice in then.choices] == [("changes", True), ("more", False)]
    return [choice.key for choice in ask.choices], [choice.key for choice in ask.choices if choice.selected]


def _chosen(name):
    answers = wizard.Answers()
    answers.record(wizard.LAYOUT, {"layout": [name]})
    return answers


def test_the_layout_step_asks_the_layout_by_name(values):
    facts = wizard.ProjectFacts(layout=wizard.IN_DOCK)
    look = wizard.step_questions(wizard.LOOK, values, facts, wizard.Answers())
    assert [ask.key for ask in look] == ["theme", "profile", "language"]
    assert _layout(values, facts) == ([wizard.CLASSIC, wizard.HYBRID, wizard.PANELS], [wizard.CLASSIC])


def test_separate_panels_is_offered_only_where_sections_can_move(values):
    """A panel without sections to move (a dock of an older layout): the layouts in the dock alone."""
    assert _layout(values, wizard.ProjectFacts()) == ([wizard.CLASSIC, wizard.HYBRID], [wizard.CLASSIC])


def test_the_layout_of_now_is_ticked(values):
    hybrid = dict(values, **{wizard.ACTION_BAR: "sections"})
    assert _layout(hybrid, wizard.ProjectFacts(layout=wizard.IN_DOCK))[1] == [wizard.HYBRID]
    assert _layout(hybrid, wizard.ProjectFacts(layout=wizard.IN_PANELS))[1] == [wizard.PANELS]


@pytest.mark.parametrize("change, now", [
    ({wizard.ACTION_BAR: "top"}, wizard.IN_DOCK),
    ({wizard.ACTION_BAR: "left"}, wizard.IN_DOCK),
    ({wizard.SECTION_HEADERS: "stacked"}, wizard.IN_DOCK),
    ({wizard.SECTION_HEADERS: "rails"}, wizard.IN_DOCK),
    ({wizard.SECTION_HEIGHT: "fit"}, wizard.IN_DOCK),
    ({}, wizard.AS_NOW),  # a section taken out by hand
    ({}, wizard.IN_PANELS),  # every section apart, one bar for all
])
def test_a_layout_that_is_none_of_them_is_kept_ticked(values, change, now):
    custom = dict(values, **change)
    assert _layout(custom, wizard.ProjectFacts(layout=now)) == (
        [wizard.CLASSIC, wizard.HYBRID, wizard.PANELS, wizard.CUSTOM], [wizard.CUSTOM])
    assert wizard.changes(custom, _chosen(wizard.CUSTOM)) == []
    assert wizard.layout_wanted(wizard.ProjectFacts(layout=now), _chosen(wizard.CUSTOM)) is None


def test_a_layout_sets_its_settings_and_never_its_name(values):
    """The panel names the layout once the settings and the sections are in place; the heights left as set stay
    with a layout in the dock."""
    custom = dict(values, **{wizard.ACTION_BAR: "top", wizard.SECTION_HEADERS: "stacked",
                             wizard.SECTION_HEIGHT: "fit", wizard.PANEL_SIZING: "manual"})
    in_dock = {wizard.SECTION_HEADERS: "rail", wizard.SECTION_HEIGHT: "fill"}

    def changed(name):
        return {change["path"]: change["value"] for change in wizard.changes(custom, _chosen(name))}

    assert changed(wizard.CLASSIC) == {wizard.ACTION_BAR: "bottom", **in_dock}
    assert changed(wizard.HYBRID) == {wizard.ACTION_BAR: "sections", **in_dock}
    assert changed(wizard.PANELS) == {wizard.ACTION_BAR: "sections", **in_dock, wizard.PANEL_SIZING: "auto"}
    assert wizard.changes(values, _chosen(wizard.HYBRID)) == [{"path": wizard.ACTION_BAR, "value": "sections"}]


def test_the_settings_of_every_layout_can_be_applied(settings):
    from core.agent.settings_reference import EFFECT_NOW
    from core.domain import layout_presets
    for name in layout_presets.PRESETS:
        rows = plan(settings, [{"path": path, "value": value}
                               for path, value in layout_presets.SETTINGS[name].items()], by_user=True)
        assert rows and {row["effect"] for row in rows} == {EFFECT_NOW}, name


@pytest.mark.parametrize("now, chosen, wanted", [
    (wizard.IN_DOCK, wizard.CLASSIC, None),  # as it is
    (wizard.IN_DOCK, wizard.HYBRID, None),
    (wizard.IN_DOCK, wizard.PANELS, wizard.IN_PANELS),
    (wizard.IN_PANELS, wizard.CLASSIC, wizard.IN_DOCK),
    (wizard.IN_PANELS, wizard.HYBRID, wizard.IN_DOCK),
    (wizard.IN_PANELS, wizard.PANELS, None),
    (wizard.AS_NOW, wizard.CUSTOM, None),  # left as they are
    (wizard.AS_NOW, wizard.PANELS, wizard.IN_PANELS),
    (wizard.AS_NOW, wizard.CLASSIC, wizard.IN_DOCK),
    ("", wizard.CLASSIC, None),  # none can move
])
def test_the_sections_move_only_when_the_layout_has_them_elsewhere(now, chosen, wanted):
    assert wizard.layout_wanted(wizard.ProjectFacts(layout=now), _chosen(chosen)) == wanted


def test_a_layout_not_asked_moves_nothing(values):
    assert wizard.layout_wanted(wizard.ProjectFacts(layout=wizard.IN_DOCK), wizard.Answers()) is None
    assert wizard.changes(values, wizard.Answers()) == []


def test_answering_without_touching_changes_nothing_when_config_json_holds_no_switch(values):
    for path in wizard.SWITCHES:
        values.pop(path, None)
    assert wizard.changes(values, _answer_as_ticked(values)) == []


def test_a_configuration_without_the_layout_settings_reads_as_classic(values):
    """A configuration from before the rails, the height of the rows or the sizing has no such setting."""
    older = {path: value for path, value in values.items()
             if path not in (wizard.SECTION_HEADERS, wizard.SECTION_HEIGHT, wizard.PANEL_SIZING)}
    assert _layout(older, wizard.ProjectFacts(layout=wizard.IN_DOCK))[1] == [wizard.CLASSIC]
    assert wizard.changes(older, _answer_as_ticked(older)) == []


def test_the_rows_and_the_heights_are_applied_at_once(settings):
    from core.agent.settings_reference import EFFECT_NOW, LIVE
    assert {wizard.SECTION_HEIGHT, wizard.PANEL_SIZING, wizard.SECTION_HEADERS, wizard.ACTION_BAR} <= LIVE
    rows = plan(settings, [{"path": wizard.PANEL_SIZING, "value": "manual"}], by_user=True)
    assert rows and rows[0]["effect"] == EFFECT_NOW


# --- the answers kept for a project (LAYER_SETTINGS.remember_answers, from 5.1.2) ----------------------------------------


def _project_question(values, answers=None):
    questions = wizard.step_questions(wizard.EXPLORING, values, wizard.ProjectFacts(), answers or wizard.Answers())
    return [ask for ask in questions if ask.key == "project"]


def test_remembering_the_answers_is_asked_with_the_tools_and_ticked_by_default(values, settings):
    assert wizard.REMEMBER_ANSWERS in wizard.PATHS
    assert {row.path: row for row in settings}[wizard.REMEMBER_ANSWERS].value is True
    (project,) = _project_question(values)
    assert project.multi and [(choice.key, choice.selected) for choice in project.choices] == [("remember", True)]
    assert wizard.step_questions(wizard.EXPLORING, values, wizard.ProjectFacts(), wizard.Answers())[-1].key == "project"


def test_the_question_of_the_project_is_asked_whatever_data_is_kept(values):
    answers = _answers_of([], [])
    assert len(_project_question(values, answers)) == 1  # EXPLORING is always there


def test_not_remembering_the_answers_is_a_change(values):
    answers = wizard.Answers()
    answers.record(wizard.EXPLORING, {"project": []})
    assert wizard.changes(values, answers) == [{"path": wizard.REMEMBER_ANSWERS, "value": False}]
    answers.record(wizard.EXPLORING, {"project": ["remember"]})
    assert wizard.changes(values, answers) == []  # the default: nothing changes
    off = dict(values, **{wizard.REMEMBER_ANSWERS: False})
    assert [choice.selected for choice in _project_question(off)[0].choices] == [False]
    assert wizard.changes(off, answers) == [{"path": wizard.REMEMBER_ANSWERS, "value": True}]



# --- the tools of the EXPLORING rail, one question per kind of layer ---------------------------------------------------

TOOLS = wizard.TOOL_SETTINGS


def _tools_step(values, data):
    answers = _answers_of(["filtering", "exporting", "agent"], data)
    questions = wizard.step_questions(wizard.EXPLORING, values, wizard.ProjectFacts(), answers)
    return answers, [ask for ask in questions if ask.key.startswith("tools_")]  # "project" comes after them


def test_the_tools_step_comes_after_the_look_and_before_the_sections_it_precedes_in_the_panel():
    assert wizard.STEPS.index(wizard.EXPLORING) == wizard.STEPS.index(wizard.LOOK) + 1
    assert wizard.STEPS.index(wizard.EXPLORING) < wizard.STEPS.index(wizard.FILTERING)


def test_the_settings_of_the_tools_are_read_by_the_setup(values):
    assert set(TOOLS.values()) <= set(wizard.PATHS) and set(TOOLS.values()) <= set(values)


def test_vector_layers_are_always_asked_the_other_kinds_when_their_data_is_ticked(values):
    _answers, questions = _tools_step(values, ["rasters", "point_clouds"])
    assert [ask.key for ask in questions] == ["tools_vector", "tools_raster", "tools_point_cloud"]
    assert [ask.key for ask in _tools_step(values, ["rasters"])[1]] == ["tools_vector", "tools_raster"]
    assert [ask.key for ask in _tools_step(values, ["point_clouds"])[1]] == ["tools_vector", "tools_point_cloud"]
    assert [ask.key for ask in _tools_step(values, [])[1]] == ["tools_vector"]  # turned off in DATA: not asked


def test_a_kind_of_data_left_as_it_is_is_asked_as_the_settings_say(values):
    values = dict(values, **{wizard.RASTER_ON: False, wizard.POINT_CLOUD_ON: True})
    questions = wizard.step_questions(wizard.EXPLORING, values, wizard.ProjectFacts(), wizard.Answers())
    assert [ask.key for ask in questions] == ["tools_vector", "tools_point_cloud", "project"]


def test_the_choices_offer_every_tool_and_show_five_by_default(values):
    for ask in _tools_step(values, ["rasters", "point_clouds"])[1]:
        kind = ask.key[len("tools_"):]
        assert ask.multi and "more" not in [choice.key for choice in ask.choices]
        # Reset is in More tools: a project pins it to the rail, the setup does not ask about it.
        assert [choice.key for choice in ask.choices] == [name for name in wizard.exploring_tools.tools_of(kind)
                                                         if name not in ("more", "reset")]
        hidden = {name.strip() for name in values[TOOLS[kind]].split(',') if name.strip()} - {"reset"}
        assert {choice.key for choice in ask.choices if not choice.selected} == hidden
        assert sum(choice.selected for choice in ask.choices) == 5


def test_the_buttons_shown_now_are_ticked(values):
    values = dict(values, **{TOOLS["vector"]: "identify, follow", TOOLS["raster"]: "similar"})
    _answers, questions = _tools_step(values, ["rasters"])
    assert [c.key for c in questions[0].choices if not c.selected] == ["identify", "follow"]
    assert [c.key for c in questions[1].choices if not c.selected] == ["similar"]


@pytest.mark.parametrize("written", ["", None, 3, "foo", "identify,follow", "Follow ; identify", "more, zoom2", ["zoom"]],
                         ids=repr)
def test_answering_as_ticked_changes_nothing_whatever_the_setting_holds(values, written):
    """Hand-written order, case, a name that no button has: the buttons hidden are the same, nothing is written."""
    values = {**values, **{path: written for path in TOOLS.values()}}
    answers = _answer_as_ticked(values)
    assert wizard.changes(values, answers) == []


def test_unticking_a_tool_writes_the_setting_of_its_kind_only(values):
    answers, questions = _tools_step(values, ["rasters", "point_clouds"])
    selections = {ask.key: [choice.key for choice in ask.choices if choice.selected] for ask in questions}
    selections['tools_vector'].remove('identify')
    answers.record(wizard.EXPLORING, selections)
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)
             if change["path"] in TOOLS.values()}
    default_hidden = {name.strip() for name in values[TOOLS['vector']].split(',') if name.strip()}
    expected = ', '.join(name for name in wizard.exploring_tools.tools_of('vector') if name in default_hidden | {'identify'})
    assert asked == {TOOLS['vector']: expected}


def test_unticking_everything_hides_every_button_but_the_locked_one(values):
    answers, _questions = _tools_step(values, [])
    answers.record(wizard.EXPLORING, {"tools_vector": []})
    asked = {change["path"]: change["value"] for change in wizard.changes(values, answers)}
    assert asked[TOOLS["vector"]] == ", ".join(name for name in wizard.exploring_tools.tools_of("vector") if name != "more")


def test_ticking_a_tool_again_empties_the_setting(values):
    values = dict(values, **{TOOLS["vector"]: "zoom, reset"})
    answers, _questions = _tools_step(values, [])
    answers.record(wizard.EXPLORING, {"tools_vector": ["zoom", "sync", "identify", "follow", "link", "reset"]})
    assert [c for c in wizard.changes(values, answers) if c["path"] in TOOLS.values()] == [
        {"path": TOOLS["vector"], "value": ""}]


def test_a_kind_not_asked_changes_nothing_even_when_hidden_tools_are_set(values):
    """Rasters turned off in DATA: their question is not asked, what the setting holds stays."""
    values = dict(values, **{TOOLS["raster"]: "zoom"})
    answers, questions = _tools_step(values, [])
    answers.record(wizard.EXPLORING, {ask.key: [c.key for c in ask.choices] for ask in questions})
    assert [change for change in wizard.changes(values, answers) if change["path"] == TOOLS["raster"]] == []


def test_the_answers_are_checked_as_the_agent_checks_a_setting(settings, values):
    answers, _questions = _tools_step(values, ["rasters", "point_clouds"])
    answers.record(wizard.EXPLORING, {"tools_vector": ["zoom"], "tools_raster": ["zoom"], "tools_point_cloud": []})
    rows = plan(settings, wizard.changes(values, answers), by_user=True)
    by_path = {row["path"]: row for row in rows}
    assert by_path[TOOLS["raster"]]["after"] == "preview, pipette, detector, similar, link, reset"
    assert all(by_path[path]["effect"] == "now" for path in TOOLS.values())


def test_answering_the_tools_leaves_reset_as_the_setting_has_it(values):
    """Reset is not asked: a setting that hides it keeps hiding it, one that does not is not made to."""
    for text, kept in (("reset", "reset"), ("", "")):
        current = dict(values, **{TOOLS["vector"]: text})
        answers, questions = _tools_step(current, [])
        shown = [choice.key for choice in questions[0].choices if choice.selected]
        answers.record(wizard.EXPLORING, {questions[0].key: [name for name in shown if name != "zoom"]})
        changes = {change["path"]: change["value"] for change in wizard.changes(current, answers)}
        assert changes[TOOLS["vector"]] == ", ".join(name for name in ("zoom", kept) if name)
