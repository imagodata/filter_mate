# -*- coding: utf-8 -*-
"""The dashboard page of the panels window set by the agent (set_module, ``dashboard``), and its turn undone or done again.

What « Placement ▸ Dashboard » and « Edit the page » do by hand: a panel on the page or back in the dock, its tiles placed
and sized, the map among them, the page kept under a name. The real panels of FilterMate (SectionPanels), the real panels
window and its page, the real layout editor, the real tools and the real undo of a turn; the project is a stand-in.
"""
import importlib
import json
import sys
import types
from unittest.mock import MagicMock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtCore, QtWidgets, controller_module, host, kinds, layout_editor, model, real_qt)
from .test_panels_window_qt import _flush, fake_map
from .test_spatial_row_qt import make_row, world as spatial_world  # noqa: F401 - the layers of a spatial filter
from .test_turn_tabs_qt import modules_tools, panel_options, project_control, turn_effects

pytestmark = [pytest.mark.unit, pytest.mark.parametrize("host", [QtWidgets.QDockWidget], indirect=True)]

dashboard_page = importlib.import_module(PKG + ".adapters.agent.dashboard_page")
pages_store = importlib.import_module(PKG + ".adapters.modules.pages_store")
grid = importlib.import_module(PKG + ".core.modules.window_grid")
row_look = importlib.import_module(PKG + ".core.modules.row_look")
relations_map = importlib.import_module(PKG + ".core.modules.relations_map")
undo_report = importlib.import_module(PKG + ".core.agent.undo_report")
PAGE = turn_effects._dashboard_label


@pytest.fixture
def relations_view(page):
    """Not at the top: its classes are made on the real Qt, which the fixtures of the page put in place."""
    return importlib.import_module(PKG + ".ui.layout.relations_view")


def _stack(sections):
    """What the stand-in of the sections of the dock lacks to let a page of its upper stack go and take it back; a panel
    removed comes back first, as in the dock (DockSections.remove_section)."""
    layout, remove = QtWidgets.QVBoxLayout(), sections.remove_section

    def remove_section(key):
        if key in sections.detached:
            sections.bring_back(key)
        layout.removeWidget(sections._pages[key])
        remove(key)
    sections.remove_section = remove_section
    sections.detached = set()
    sections.is_open = lambda _key: False
    sections.place_top = lambda key: layout.addWidget(sections._pages[key])
    sections.release_top = lambda key: layout.removeWidget(sections._pages[key])
    return layout


@pytest.fixture
def page(layout_editor, monkeypatch):  # noqa: F811
    """The panels A (m1: a count m1.w1, a range m1.w2), B (m2) and C (m3), copies of it, in the upper stack of the dock;
    ``run`` plays calls of the agent as its recorder finds them, a function being what the user does meanwhile."""
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl._status_timer.stop()  # every half second it reads the layers, stand-ins here: a slow test let it go off
    store = controller_module.store
    monkeypatch.setattr(store, "read_modules", lambda project=None, read=store.read_modules: read())
    monkeypatch.setattr(store, "writable", lambda project=None: state.writable)
    monkeypatch.setattr(store, "write_modules", lambda data, project=None, write=store.write_modules: write(data))
    monkeypatch.setattr(panel_options, "running_dock", lambda: dock)
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    monkeypatch.setattr(project_control, "map_has_layer", lambda: True)
    monkeypatch.setattr(sys.modules["qgis.gui"], "QgsDockWidget", QtWidgets.QDockWidget, raising=False)
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    monkeypatch.setattr(section_panels, "_save", lambda _groups: None)
    monkeypatch.setattr(section_panels, "_saved", lambda: ())
    dock.dockWidgetContents.layout().addLayout(_stack(dock._fm_sections))
    dock.setObjectName("FilterMate")
    dock.setWidget(dock.dockWidgetContents)
    main = QtWidgets.QMainWindow()
    main.resize(1200, 800)
    main.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
    state.data = [dict(state.data[0], title="A", place="top")]
    ctrl.reload()
    for title in "BC":
        ctrl.create(title, source_id="m1", place="top")
    panels = dock._fm_panels = section_panels.SectionPanels(dock, main)
    monkeypatch.setattr(panels, "_screens", lambda: ([(0, 0, 1920, 1040)], 0))  # room for the twelve columns
    main.show()
    _flush()
    tools = modules_tools.ModuleTools(dock, MagicMock())
    answers = []

    def run(*calls):
        recorder = turn_effects.EffectsRecorder()
        for call in calls:
            if callable(call):
                call()
            else:
                recorder.before_call(types.SimpleNamespace(name=call[0], arguments=call[1]))
                answers.append(tools.run(*call))
                recorder.after_call()
            _flush()
        return recorder.finish()

    def back(effects, undo=True):
        found = turn_effects.apply_effects(effects, undo=undo)
        _flush()
        return found

    def shown():
        """The panels on the page, those of the panels of QGIS, the others in the dock."""
        names = {model.section_key(panel["id"]): panel["title"] for panel in ctrl.modules()}
        apart = [[names[key] for key in group] for group in panels.groups()]
        return [names[key] for key in panels.windowed()], apart, [
            title for key, title in names.items() if key in panels.in_dock()]
    yield types.SimpleNamespace(run=run, back=back, shown=shown, answers=answers, panels=panels, editor=editor, ctrl=ctrl,
                                state=state, project=project, dock=dock, entries=entries, main=main, tools=tools)
    if editor.editing:
        editor.finish()
    panels.shutdown()
    _flush()
    main.takeCentralWidget()
    main.removeDockWidget(dock)
    dock.setParent(None)
    main.close()
    main.deleteLater()


def _set(panel="m1", **wanted):
    return "set_module", {"module_id": panel, "dashboard": wanted}


def _kinds(effects):
    return sorted(effect[0] for effect in effects)


def _stored(page):
    """The panels window as the layout of the project keeps it."""
    return json.loads(page.entries[("FilterMate", "ui_layout")]).get("window") or {}


# --- a panel on the page, and back ----------------------------------------------------------------------------------

def test_a_panel_goes_on_the_page_comes_back_with_undo_and_goes_again_with_redo(page):
    assert page.shown() == ([], [], ["A", "B", "C"])
    effects = page.run(_set("m2", on=True))
    assert page.shown() == (["B"], [], ["A", "C"]) and page.panels._panels_window.isVisible()
    answer = page.answers[0]
    assert "note" not in answer and answer["module"]["dashboard"] is True
    assert answer["dashboard"]["panels"] == ["m2"] and answer["dashboard"]["map"] is False
    assert set(answer["dashboard"]["tiles"]) == {"m2", "m2.w1", "m2.w2"}
    assert _stored(page)["members"] == ["module_m2"]
    assert _kinds(effects) == ["dashboard"]  # nothing of the panel itself changed
    assert page.back(effects) == ([PAGE()], []) and page.shown() == ([], [], ["A", "B", "C"])
    assert not page.panels._panels_window.isVisible()
    assert page.back(effects, undo=False) == ([PAGE()], []) and page.shown() == (["B"], [], ["A", "C"])
    assert page.back(effects) == ([PAGE()], []) and page.shown() == ([], [], ["A", "B", "C"])
    assert not _stored(page).get("members")


def test_a_panel_leaves_the_page_and_undo_puts_it_back_at_its_rank(page):
    for name in ("m1", "m2", "m3"):
        page.panels.to_window(model.section_key(name))
    _flush()
    effects = page.run(_set("m2", on=False))
    assert page.shown() == (["A", "C"], [], ["B"]) and "dashboard" not in page.answers[0]["module"]
    assert page.back(effects) == ([PAGE()], []) and page.shown() == (["A", "B", "C"], [], [])


def test_a_panel_goes_back_to_the_panel_of_qgis_and_to_the_tab_it_was_in(page):
    assert page.panels.detach("module_m1") and page.panels.move("module_m2", page.panels.panel("module_m1"))
    assert page.panels.move("module_m3", page.panels.panel("module_m1"))
    before = page.panels.places()
    assert page.shown() == ([], [["A", "B", "C"]], [])
    effects = page.run(_set("m2", on=True))
    assert page.shown() == (["B"], [["A", "C"]], [])
    after = page.panels.places()
    assert page.back(effects) == ([PAGE()], []) and page.panels.places() == before
    assert page.back(effects, undo=False) == ([PAGE()], []) and page.panels.places() == after


def test_the_only_panel_of_a_panel_of_qgis_goes_back_to_one_of_its_own(page):
    assert page.panels.detach("module_m3")
    effects = page.run(_set("m3", on=True))
    assert page.shown() == (["C"], [], ["A", "B"])
    assert page.back(effects) == ([PAGE()], []) and page.shown() == ([], [["C"]], ["A", "B"])


def test_where_the_window_cannot_open_the_agent_is_told_and_nothing_moves(page, monkeypatch):
    monkeypatch.setattr(page.panels, "_window", None)
    monkeypatch.setattr(page.panels, "_main_window", lambda: None)
    effects = page.run(_set("m1", on=True))
    assert "A (m1) stays in the dock" in page.answers[0]["note"] and "dashboard" not in page.answers[0]["module"]
    assert not effects and page.shown() == ([], [], ["A", "B", "C"])
    page.run(_set("m1", map=True))
    assert page.answers[1]["note"] == dashboard_page.EMPTY
    page.dock._fm_panels = None  # a dock without panels of its own
    page.run(_set("m1", on=True))
    assert page.answers[2]["note"] == dashboard_page.NO_WINDOW


def test_a_panel_the_user_moved_since_stays_and_is_named(page):
    effects = page.run(_set("m1", on=True), _set("m2", on=True))
    assert [effect[0] for effect in effects] == ["dashboard"]  # two calls in a row: one effect
    page.panels.detach("module_m1")  # out of the window, by its menu
    assert page.shown() == (["B"], [["A"]], ["C"])
    assert page.back(effects) == ([PAGE()], ["A"]) and page.shown() == ([], [["A"]], ["B", "C"])


def test_a_panel_made_and_put_on_the_page_in_one_turn_goes_and_comes_back_there(page):
    effects = page.run(("create_module", {"title": "N", "place": "top"}), _set("m4", on=True))
    assert page.shown()[0] == ["N"] and "note" not in page.answers[1]
    done, left = page.back(effects)
    assert not left and PAGE() in done and [panel["title"] for panel in page.ctrl.modules()] == ["A", "B", "C"]
    assert page.shown() == ([], [], ["A", "B", "C"])
    done, left = page.back(effects, undo=False)
    assert not left and PAGE() in done and page.shown() == (["N"], [], ["A", "B", "C"])


def test_a_panel_removed_from_the_page_comes_back_on_it(page):
    for name in ("m1", "m2"):
        page.panels.to_window(model.section_key(name))
    _flush()
    page.panels.set_page(tiles={"m2.w2": {"column": 0, "row": 0, "wide": 8}})
    _flush()
    before = page.panels.places()
    effects = page.run(("remove_module", {"module_id": "m1"}))
    assert page.shown()[0] == ["B"]
    done, left = page.back(effects)
    assert not left and page.panels.places() == before, (page.panels.places(), before)


def test_the_panel_it_opens_with_stays_in_the_dock_and_the_agent_is_told(page):
    page.ctrl.create("D", source_id="m1", place="bottom", mate="m2")
    page.run(_set("m2", on=True))
    assert page.answers[0]["note"] == dashboard_page.MATE_STAYS.format(title="D", id="m4")


# --- the tiles, the map, columns ------------------------------------------------------------------------------------

def _cells(page):
    return page.panels.page_cells()


def test_the_agent_places_and_sizes_a_tile_and_reads_where_it_stands(page):
    before = page.panels.places()
    effects = page.run(_set("m1", on=True, tiles={"m1.w2": {"column": 6, "row": 2, "wide": 6, "high": 12}}))
    answer = page.answers[0]
    assert answer["dashboard"]["tiles"]["m1.w2"] == [6, 2, 6, 12] == list(_cells(page)["m1.w2"]), answer
    assert "note" not in answer
    kept = _stored(page)["grid"]
    assert grid.read(kept)["m1.w2"] == (6, 2, 6, 12)
    after = page.panels.places()
    assert page.back(effects) == ([PAGE()], []) and page.panels.places() == before
    assert page.back(effects, undo=False) == ([PAGE()], []) and page.panels.places() == after
    assert _cells(page)["m1.w2"] == (6, 2, 6, 12) and _stored(page)["grid"] == kept


def test_a_tile_the_page_puts_elsewhere_is_said_with_its_place(page):
    page.run(_set("m1", on=True, tiles={"m1.w2": {"column": 0, "row": 50, "wide": 2}}))
    answer, cell = page.answers[0], _cells(page)["m1.w2"]
    assert cell[1] < 50 and cell[2] > 2 and answer["dashboard"]["tiles"]["m1.w2"] == list(cell)
    assert dashboard_page.ELSEWHERE.format(
        tiles=f"m1.w2 (row 50 asked, {cell[1]}; wide 2 asked, {cell[2]})") in answer["note"], answer["note"]


def test_a_tile_that_is_not_on_the_page_is_said_and_the_others_are_placed(page):
    page.run(_set("m1", on=True, tiles={"m2.w1": {"row": 0}, "map": {"wide": 6}, "m1.w1": {"wide": 5}}))
    answer = page.answers[0]
    assert dashboard_page.NO_TILE.format(names="m2.w1, map") in answer["note"] and _cells(page)["m1.w1"][2] == 5


def test_what_is_wrong_in_the_call_changes_nothing(page):
    writes, entries = page.state.writes, dict(page.entries)
    for wrong in ({"on": "yes"}, {"on": True, "tiles": {"m9.w1": {"row": 0}}}, {"on": True, "use": "Meeting"},
                  {"on": True, "save": True}, {"on": True, "save": "two\nlines"}, {"on": True, "forget": "Meeting"},
                  {"on": True, "show": "legend"}):
        with pytest.raises(modules_tools.ToolFailure):
            page.run(_set("m1", **wrong))
    assert page.shown() == ([], [], ["A", "B", "C"]) and page.state.writes == writes and page.entries == entries


def test_the_tiles_the_user_moved_since_stay_and_the_page_is_named(page):
    page.panels.to_window("module_m1")
    _flush()
    effects = page.run(_set("m1", tiles={"m1.w2": {"wide": 9}}))
    page.panels._panels_window.board.put_tiles({"m1.w1": {"wide": 7}})  # as the user, on « Edit the page »
    _flush()
    mine = _cells(page)
    assert page.back(effects) == ([], [PAGE()]) and _cells(page) == mine


def test_the_map_shows_among_the_tiles_and_hides_again_with_undo(page):
    page.panels.to_window("module_m1")
    fake_map(page.panels._panels_window)
    _flush()
    before = page.panels.places()
    effects = page.run(_set("m1", map=True, tiles={"map": {"column": 0, "row": 2, "wide": 8}}))
    answer = page.answers[0]["dashboard"]
    assert answer["map"] is True and answer["tiles"]["map"][:3] == [0, 2, 8] and "note" not in page.answers[0]
    assert _stored(page)["map"]["shown"] is True
    assert page.back(effects) == ([PAGE()], []) and page.panels.places() == before and "map" not in _cells(page)
    assert page.back(effects, undo=False) == ([PAGE()], []) and _cells(page)["map"][:3] == (0, 2, 8)
    page.run(_set("m1", map=False))
    assert page.answers[-1]["dashboard"]["map"] is False and "map" not in _cells(page)


def test_columns_the_user_chose_stay_until_tiles_are_asked_and_undo_gives_them_back(page):
    page.panels.to_window("module_m1")
    page.panels._panels_window.set_layout("columns", by_user=True)
    _flush()
    page.run(_set("m2", on=True))
    answer = page.answers[0]
    assert answer["dashboard"]["layout"] == "columns" and "tiles" not in answer["dashboard"]
    assert answer["note"] == dashboard_page.COLUMNS_KEPT
    before = page.panels.places()
    effects = page.run(_set("m2", tiles={"m2.w2": {"wide": 9}}))
    assert page.answers[1]["note"].startswith(dashboard_page.PAGE_AGAIN) and _cells(page)["m2.w2"][2] == 9
    assert page.back(effects) == ([PAGE()], []) and page.panels.places() == before and _cells(page) is None


def test_a_window_too_narrow_for_twelve_columns_is_said_and_the_page_kept_whole(page):
    page.panels.to_window("module_m1")
    window = page.panels._panels_window
    window.resize(500, 600)
    _flush()
    assert window.board.shown_columns < grid.COLUMNS
    page.run(_set("m1", tiles={"m1.w2": {"column": 3, "row": 2, "wide": 9}}))
    assert _cells(page)["m1.w2"][0] == 3 and _cells(page)["m1.w2"][2] == 9
    assert dashboard_page.NARROW.format(columns=window.board.shown_columns) in page.answers[0]["note"]


def test_with_the_window_closed_with_the_dock_no_tile_is_placed_and_it_is_said(page):
    page.panels.to_window("module_m1")
    page.panels._hidden_with_dock = True
    page.panels._panels_window.hide()
    _flush()
    before = page.panels.places()
    page.run(_set("m1", tiles={"m1.w2": {"wide": 9}}))
    assert page.answers[0]["note"] == f"{dashboard_page.UNPLACED} {dashboard_page.NOT_SHOWN}"
    assert page.panels.places() == before


def test_with_the_window_closed_with_the_dock_a_panel_a_map_and_a_page_are_said_to_show_later(page):
    """Review of 27/12/2026: only the tiles said it, the panel went into a window nobody sees and it was « done »."""
    page.panels.to_window("module_m1")
    fake_map(page.panels._panels_window)
    page.run(_set("m1", save="Meeting"))
    page.panels._hidden_with_dock = True
    page.panels._panels_window.hide()
    for asked in ({"on": True}, {"map": True}, {"use": "Meeting"}):
        page.run(_set("m2", **asked))
        assert page.answers[-1]["note"] == dashboard_page.NOT_SHOWN, asked
    page.run(_set("m2", rename={"Meeting": "Committee"}))
    assert "note" not in page.answers[-1]  # nothing to see of a name


def test_a_tile_asked_where_it_stands_keeps_the_page(page):
    """Review of 27/12/2026: nothing was kept, and a page that arranges itself moves the tile later."""
    page.run(_set("m1", on=True))
    column, row, wide, high = _cells(page)["m1.w2"]
    assert not _stored(page).get("grid")
    effects = page.run(_set("m1", tiles={"m1.w2": {"column": column, "row": row, "wide": wide, "high": high}}))
    assert "note" not in page.answers[-1] and grid.read(_stored(page)["grid"])["m1.w2"] == (column, row, wide, high)
    assert page.back(effects) == ([PAGE()], []) and not _stored(page).get("grid")


def test_undo_does_not_take_away_the_tiles_the_user_placed_since_on_the_page(page):
    page.panels.to_window("module_m1")
    _flush()
    effects = page.run(_set("m1", tiles={"m1.w2": {"wide": 9}}))
    page.panels.to_window("module_m2")  # as the user, and its tile placed on « Edit the page »
    _flush()
    page.panels._panels_window.board.put_tiles({"m2.w2": {"wide": 8}})
    _flush()
    mine = _cells(page)
    assert page.back(effects) == ([], [PAGE()]) and _cells(page) == mine


def test_a_map_qgis_cannot_make_is_not_said_done(page):
    page.panels.to_window("module_m1")
    page.panels._panels_window.window_map.failed = "no canvas"
    _flush()
    effects = page.run(_set("m1", map=True))
    answer = page.answers[0]
    assert answer["note"] == dashboard_page.NO_MAP and answer["dashboard"]["map"] is False and not effects


def test_where_there_is_no_window_yet_the_page_is_put_back_as_it_will_open(page):
    """Review of 27/12/2026: with no window and no panel on the page, its layout, its tiles and its map were passed over,
    and Undo said it was done."""
    assert page.panels._panels_window is None
    wanted = dict(page.panels.places(), layout="columns", map={"shown": True}, grid=grid.written({"m1.w1": (0, 0, 6, 4)}))
    assert page.panels.put_places(wanted) == [] and page.panels.places() == wanted
    automatic = dict(wanted, layout="grid", map={}, grid={})
    assert page.panels.put_places(automatic) == [] and page.panels.places() == automatic


def test_the_page_is_not_set_while_the_panels_filter(page, monkeypatch):
    """Review of 27/12/2026: its menu is greyed out then, and ``dashboard`` alone went through."""
    monkeypatch.setattr(page.ctrl, "working", lambda: True)
    with pytest.raises(modules_tools.ToolFailure, match="filtering"):
        page.run(_set("m1", on=True))
    assert page.shown() == ([], [], ["A", "B", "C"])


def test_a_panel_apart_in_qgis_comes_back_to_the_dock_when_asked_off_the_page(page):
    """Review of 27/12/2026: nothing was done, and nothing said, where the skill says « false back to the dock »."""
    assert page.panels.detach("module_m2")
    effects = page.run(_set("m2", on=False))
    assert page.shown() == ([], [], ["A", "B", "C"]) and "note" not in page.answers[0]
    assert page.back(effects) == ([PAGE()], []) and page.shown() == ([], [["B"]], ["A", "C"])


# --- the map of the relations ---------------------------------------------------------------------------------------

def test_the_tab_of_the_relations_is_shown_and_read_and_undo_shows_the_page_again(page, relations_view, monkeypatch):
    link = relations_map.Link("p", "id", "layer", "place")
    modules = page.ctrl.modules()
    layer = modules[0]["rows"][1]["layer_id"]
    drawn = relations_map.build(modules, model.duos(modules), {layer: "Places", "p": "Districts"},
                                lambda _layers: [link._replace(child=layer)], ["p", layer])
    monkeypatch.setattr(relations_view, "read_project", lambda dock: (drawn, {layer: "Places", "p": "Districts"}, {}))
    page.panels.to_window("module_m1")
    _flush()
    window, before = page.panels._panels_window, page.panels.places()
    effects = page.run(_set("m1", show="relations"))
    answer = page.answers[0]["dashboard"]
    assert window.tab() == "relations" and answer["show"] == "relations" and "note" not in page.answers[0]
    assert answer["relations"] == relations_map.facts(drawn, {layer: "Places", "p": "Districts"})
    assert "links" in answer["relations"]
    assert page.back(effects) == ([PAGE()], []) and window.tab() == "dashboard" and page.panels.places() == before
    assert page.back(effects, undo=False) == ([PAGE()], []) and window.tab() == "relations"
    window.show_tab("dashboard")  # the user, since: it stays, and is no change to say
    assert page.back(effects) == ([], []) and window.tab() == "dashboard"


def test_the_relations_are_read_with_no_panel_on_the_page_and_never_fail_the_call(page, relations_view, monkeypatch):
    drawn = relations_map.build([], {}, {}, lambda _layers: [])
    monkeypatch.setattr(relations_view, "read_project", lambda dock: (drawn, {}, {}))
    assert not page.run(_set("m1", show="relations"))
    assert page.answers[0]["note"] == dashboard_page.EMPTY and page.answers[0]["dashboard"] == {"relations": {"links": []}}
    monkeypatch.setattr(relations_view, "read_project", lambda dock: 1 / 0)
    page.run(_set("m1", show="relations"))
    assert page.answers[1]["dashboard"] == {"relations": {"unread": True}}


# --- the page under a name ------------------------------------------------------------------------------------------

def test_the_page_is_kept_under_a_name_and_shown_again_and_each_is_undone(page):
    layout = ("FilterMate", "panel_pages")
    made = page.run(_set("m1", on=True, tiles={"m1.w2": {"column": 6, "row": 2, "wide": 6}}, save="Meeting"))
    assert page.answers[0]["dashboard"]["saved"] == ["Meeting"] and layout in page.entries
    kept = {part: value for part, value in page.panels.places().items() if part != "apart"}
    page.run(_set("m1", on=False), _set("m2", on=True))
    assert page.shown()[0] == ["B"]
    before = page.panels.places()
    used = page.run(_set("m3", use="meeting"))
    assert "note" not in page.answers[-1]
    assert {part: value for part, value in page.panels.places().items() if part != "apart"} == kept
    assert page.back(used) == ([PAGE()], []) and page.panels.places() == before and layout in page.entries
    again = page.run(_set("m2", save="Meeting"))
    assert pages_store.read_pages()["Meeting"]["page"] == ["module_m2"]
    assert page.back(again) == ([PAGE()], []) and pages_store.read_pages()["Meeting"]["page"] == ["module_m1"]
    page.back(made)  # B stays on the page, put there since
    assert layout not in page.entries and page.shown()[0] == ["B"]


def test_a_page_kept_is_replaced_renamed_and_forgotten_and_each_is_undone(page):
    """Review of 27/12/2026: neither forgotten nor renamed, and « keep as meeting » replaced « Meeting » without a word."""
    page.run(_set("m1", on=True, save="Meeting"), _set("m2", on=True, save="Both"))

    def names():
        return list(pages_store.read_pages())
    replaced = page.run(_set("m2", save="meeting"))
    assert page.answers[-1]["note"] == dashboard_page.REPLACED.format(name="Meeting") and names() == ["meeting", "Both"]
    assert page.back(replaced) == ([PAGE()], []) and names() == ["Meeting", "Both"]
    renamed = page.run(_set("m2", rename={"meeting": "Committee"}))
    assert page.answers[-1]["dashboard"]["saved"] == names() == ["Committee", "Both"] and "note" not in page.answers[-1]
    assert page.back(renamed) == ([PAGE()], []) and names() == ["Meeting", "Both"]
    forgotten = page.run(_set("m3", forget="Meeting"))  # a panel that is not on the page: the name alone goes
    assert names() == ["Both"] and page.shown()[0] == ["A", "B"]
    assert page.back(forgotten) == ([PAGE()], []) and names() == ["Meeting", "Both"]
    assert page.back(forgotten, undo=False) == ([PAGE()], []) and names() == ["Both"]


def test_the_pages_kept_follow_their_panels_and_their_widgets(page):
    """Review of 27/12/2026: only the page of the window did: a panel made anew took the place of the one deleted."""
    page.run(_set("m1", on=True, tiles={"m1.w1": {"wide": 5}, "m1.w2": {"wide": 9}}), _set("m2", on=True, save="Both"))
    kept = pages_store.read_pages()["Both"]
    assert {"m1.w1", "m1.w2"} <= set(grid.read(kept["grid"]))
    effects = page.run(("split_module", {"module_id": "m1", "parts": [{"title": "N", "widgets": ["m1.w2"]}]}))
    tiles = grid.read(pages_store.read_pages()["Both"]["grid"])
    assert "m1.w2" not in tiles and tiles["m4.w1"] == grid.read(kept["grid"])["m1.w2"]
    done, left = page.back(effects)
    assert not left and pages_store.read_pages()["Both"] == kept, (done, pages_store.read_pages()["Both"], kept)
    effects = page.run(("remove_module", {"module_id": "m1"}))
    assert pages_store.read_pages()["Both"]["page"] == ["module_m2"]
    assert not [name for name in grid.read(pages_store.read_pages()["Both"]["grid"]) if "m1" in name]
    done, left = page.back(effects)
    assert not left and pages_store.read_pages()["Both"] == kept


def test_a_page_whose_panels_left_shows_the_others_and_says_it(page):
    page.run(_set("m1", on=True), _set("m2", on=True, save="Both"), ("remove_module", {"module_id": "m1"}))
    pages = pages_store.read_pages()  # a FilterMate that does not know them deletes a panel and leaves its name there
    assert pages_store.write_pages({"Both": dict(pages["Both"], page=["module_m1", "module_m2"])})
    page.run(_set("m2", on=False), _set("m3", use="Both"))
    assert page.shown()[0] == ["B"] and page.answers[-1]["note"] == dashboard_page.GONE.format(count=1)
    page.run(("remove_module", {"module_id": "m2"}))
    with pytest.raises(modules_tools.ToolFailure, match="all left the project"):
        page.run(_set("m3", use="Both"))


def test_a_name_the_project_refuses_is_said(page):
    page.panels.to_window("module_m1")
    page.project.writeEntry = lambda scope, key, text: key != "panel_pages" and (
        page.entries.__setitem__((scope, key), text) or True)
    page.run(_set("m1", save="Meeting"))
    assert page.answers[0]["note"] == dashboard_page.NOT_SAVED and "saved" not in page.answers[0]["dashboard"]


def test_the_pages_of_a_newer_filtermate_are_left_alone_and_undo_of_the_rest_is_whole(page):
    """Review of 27/12/2026: the note said that the project refused to write, and Undo of a panel sent to the page that
    it was left, for pages the turn never set."""
    newer = page.entries[("FilterMate", "panel_pages")] = '{"version": 9, "pages": {}}'
    for asked in ({"save": "Meeting"}, {"use": "Meeting"}, {"forget": "Meeting"}, {"rename": {"Meeting": "X"}}):
        with pytest.raises(modules_tools.ToolFailure, match="newer FilterMate"):
            page.run(_set("m1", on=True, **asked))
    effects = page.run(_set("m1", on=True))
    assert page.back(effects) == ([PAGE()], []) and page.shown() == ([], [], ["A", "B", "C"])
    assert page.entries[("FilterMate", "panel_pages")] == newer


def test_what_the_project_keeps_of_the_panels_is_what_a_filtermate_without_the_pages_reads(page):
    """What the agent sets of the page is in the layout as « Edit the page » writes it; only the pages under a name are
    new, in an entry of their own that nothing else reads."""
    page.run(_set("m1", on=True, tiles={"m1.w2": {"wide": 9}}))
    before = page.entries[("FilterMate", "ui_layout")]
    page.run(_set("m1", save="Meeting"))
    assert set(page.entries) == {("FilterMate", "ui_layout"), ("FilterMate", "panel_pages")}
    assert page.entries[("FilterMate", "ui_layout")] == before
    assert set(json.loads(before)["window"]) <= {"members", "sizes", "geometry", "sized", "maximized", "full_screen",
                                                 "layout", "grid", "map", "zones"}


# --- a session open, a layout the project refuses, the rank on the page ---------------------------------------------

def test_while_a_layout_session_is_open_undo_leaves_the_page_and_says_it(page):
    effects = page.run(_set("m1", on=True))
    assert page.editor.begin_panel("module_m2")
    with pytest.raises(modules_tools.ToolFailure):
        page.run(_set("m1", on=False))
    assert page.back(effects) == ([], [PAGE()]) and page.shown()[0] == ["A"]
    page.editor.finish()
    assert page.back(effects) == ([PAGE()], []) and page.shown()[0] == []


def test_undo_gives_the_reason_of_each_thing_of_the_page_it_leaves(page):
    """« Changed since » only of what the user changed; what could not be put back may be tried again."""
    def reasons(effects):
        return [(str(name), undo_report.why(name)) for name in page.back(effects)[1]]
    effects = page.run(_set("m1", on=True), _set("m2", on=True, tiles={"m2.w2": {"wide": 9}}))
    assert page.editor.begin_panel("module_m3")
    assert reasons(effects) == [(PAGE(), undo_report.FAILED)]
    page.editor.finish()
    page.panels.detach("module_m1")  # by its menu, then a tile on « Edit the page »
    page.panels._panels_window.board.put_tiles({"m2.w2": {"wide": 7}})
    _flush()
    assert reasons(effects) == [("A", undo_report.CHANGED), (PAGE(), undo_report.CHANGED)]


def _drag(page, *titles):
    """The tabs above FILTERING as the user drags them: only the layout of the dock is written."""
    rail = page.dock._fm_sections.top_rail
    keys = {panel["title"]: model.section_key(panel["id"]) for panel in page.ctrl.modules()}
    dragged = [keys[title] for title in titles]
    others = [key for key in rail.sections() if key not in dragged]
    rail.set_sections([key for key in others if key not in keys.values()] + dragged + [
        key for key in others if key in keys.values()])
    page.editor.sections_changed()


def test_a_tab_the_user_moved_since_does_not_hold_the_page_back(page):
    """Review of 27/12/2026: the tabs left to the user and the panels that could not come back have one name, and Undo
    passed over the page without a word."""
    page.ctrl.create("D", source_id="m1", place="top")
    effects = page.run(("set_module", {"module_id": "m3", "position": 0}), _set("m4", on=True))
    assert page.shown()[0] == ["D"]
    _drag(page, "A", "C", "B")
    assert page.back(effects) == ([PAGE()], [turn_effects._modules_label()]) and page.shown()[0] == []


def test_the_page_is_named_when_the_panels_could_not_be_put_back(page, monkeypatch):
    effects = page.run(("create_module", {"title": "N", "place": "top"}), _set("m1", on=True))
    monkeypatch.setattr(turn_effects, "_panels_back", lambda *_args: None)
    assert page.back(effects) == ([], [turn_effects._modules_label(), PAGE()]) and page.shown()[0] == ["A"]


def test_a_page_that_was_not_read_before_the_call_is_named_by_undo(page, monkeypatch):
    """Review of 27/12/2026: no effect was noted, and Undo forgot the page without a word."""
    read, reads = dashboard_page.state, []

    def broken_once(dock):
        reads.append(dock)
        if len(reads) == 1:
            raise RuntimeError("no window")
        return read(dock)
    monkeypatch.setattr(dashboard_page, "state", broken_once)
    effects = page.run(_set("m1", on=True))
    assert page.shown()[0] == ["A"] and _kinds(effects) == ["dashboard"]
    assert page.back(effects) == ([], [PAGE()]) and page.shown()[0] == ["A"]


def test_a_layout_the_project_refuses_is_said_once(page):
    assert page.editor.place_row("m1.w1", 1) and page.editor.place_row("m1.w1", 0)  # a panel the layout arranges
    page.project.writeEntry = lambda *_args: False
    page.run(("set_module", {"module_id": "m2", "position": 0, "dashboard": {"on": True}}))
    assert page.answers[0]["note"].count(row_look.NOT_KEPT) == 1


@pytest.mark.parametrize("call", [
    ("set_widget", {"widget_id": "m1.w2", "options": {"position": 0}}),
    ("set_module", {"module_id": "m2", "position": 0}), _set("m1", on=True)])
def test_a_layout_the_project_refuses_to_keep_is_said(page, call):
    """Left of n° 291: the move was answered as done, and gone once the project was opened again."""
    assert page.editor.place_row("m1.w1", 1) and page.editor.place_row("m1.w1", 0)  # a panel the layout arranges
    page.project.writeEntry = lambda *_args: False
    page.run(call)
    assert row_look.NOT_KEPT in page.answers[0].get("note", "")


def test_a_widget_moved_says_its_rank_on_the_page_only_when_it_is_not_the_one_asked(page):
    rows = page.state.data[0]["rows"]
    page.state.data[0]["rows"] = [*rows, dict(rows[1], id="m1.w3", title="other", field="p")]
    page.ctrl.reload()
    page.panels.to_window("module_m1")
    _flush()
    page.run(("set_widget", {"widget_id": "m1.w3", "options": {"position": 1}}))
    assert "note" not in page.answers[0], page.answers[0]["note"]  # the automatic page follows the rows of its panels
    page.run(("set_widget", {"widget_id": "m1.w3", "options": {"position": 0}}))  # but shows the figures first
    assert page.answers[1]["note"] == row_look.ON_PAGE.format(rank=1, place=0)


# --- the margin of a panel, the icon of a widget --------------------------------------------------------------------

def test_the_buttons_of_the_margin_are_one_choice_for_the_duo_and_undo_forgets_it(page, monkeypatch):
    page.ctrl.create("D", source_id="m1", place="bottom", mate="m2")
    monkeypatch.setattr(page.ctrl._margin, "buttons", lambda module_id: (("zoom", "pick", "flash"), ("pick", "flash")))
    monkeypatch.setattr(page.ctrl._margin, "refresh", lambda: None)  # the layers of the project are stand-ins
    held = {panel["id"]: panel.get("margin") for panel in page.ctrl.modules()}
    effects = page.run(("set_module", {"module_id": "m2", "margin": {"zoom": False}}))
    assert page.answers[0]["margin"] == ["pick", "flash"] and "note" not in page.answers[0]
    assert [panel.get("margin") for panel in page.ctrl.modules()] == [None, {"zoom": False}, None, {"zoom": False}]
    done, left = page.back(effects)
    assert done and not left and {panel["id"]: panel.get("margin") for panel in page.ctrl.modules()} == held
    page.back(effects, undo=False)
    page.run(("set_module", {"module_id": "m4", "margin": {"cut": True}}))
    assert "gives" not in page.answers[-1]["note"] and "no button cut" in page.answers[-1]["note"]
    page.run(("set_module", {"module_id": "m4", "margin": {}}))
    assert all(panel.get("margin") is None for panel in page.ctrl.modules())
    with pytest.raises(modules_tools.ToolFailure, match="zoom, pick, flash"):
        page.run(("set_module", {"module_id": "m2", "margin": {"lasso": True}}))


def test_a_panel_without_a_margin_keeps_the_choice_and_says_it(page, monkeypatch):
    monkeypatch.setattr(page.ctrl._margin, "holder", lambda *_args: None)
    page.run(("set_module", {"module_id": "m1", "margin": {"zoom": False}}))
    assert "shows no margin now" in page.answers[0]["note"] and page.answers[0]["margin"] == []
    assert page.ctrl.modules()[0]["margin"] == {"zoom": False}


def test_the_icon_of_a_widget_is_set_told_and_undone(page, spatial_world):  # noqa: F811
    rows = [make_row(id=f"m1.w{number}", icon=kinds.get("spatial").icon) for number in (1, 2)]
    page.state.data = [dict(page.state.data[0], rows=rows), *page.state.data[1:]]
    page.ctrl.reload()
    _flush()
    effects = page.run(("set_widget", {"widget_id": "m1.w1", "options": {"icon": "tree"}}))
    assert page.answers[0]["module"]["rows"][0]["icon"] == "tree" and "note" not in page.answers[0], page.answers[0]
    done, left = page.back(effects)
    assert done and not left and page.ctrl.modules()[0]["rows"][0]["icon"] == kinds.get("spatial").icon
    page.run(("set_widget", {"widget_id": "m2.w2", "options": {"icon": "tree"}}))
    assert page.answers[-1]["note"] == row_look.ICON_KEPT  # a range has no button


# --- the layout a turn gave to a project that had none ----------------------------------------------------------------

LAYOUT = ("FilterMate", "ui_layout")
TURNS = {
    "a panel made": ("create_module", {"title": "New"}),
    "a panel renamed": ("set_module", {"module_id": "m2", "title": "Z"}),
    "a tab moved": ("set_module", {"module_id": "m2", "position": 0}),
    "a widget moved": ("set_widget", {"widget_id": "m1.w2", "options": {"position": 0}}),
    "a panel on the page": _set("m2", on=True),
    "a panel removed": ("remove_module", {"module_id": "m2"}),
}


def _without_layout(page):
    """The project as one that has no layout of its own, saved so: its panels follow the profile."""
    page.entries.pop(LAYOUT, None)
    page.editor._state, page.editor._version = page.editor.capture(), 0


@pytest.mark.parametrize("turn", list(TURNS))
def test_undo_takes_away_the_layout_the_turn_gave_to_a_project_that_had_none(page, turn):
    """29/12/2026: any change of the panels writes one, and Undo left it: the project no longer followed the profile."""
    _without_layout(page)

    def shown():
        return page.editor.tab_order(), page.editor.row_lines(), page.shown()
    before, effects = shown(), page.run(TURNS[turn])
    after = shown()
    assert LAYOUT in page.entries and page.editor._version == 1 and after != before or turn == "a panel renamed"
    for _again in range(2):
        assert page.back(effects)[1] == []
        assert LAYOUT not in page.entries and page.editor._version == 0 and shown() == before
        page.back(effects, undo=False)
        assert shown() == after
        page.ctrl.reload()  # the project opened again: the same, whether Redo needed a layout for it or not
        _flush()
        assert shown() == after


def test_the_layout_of_the_first_of_two_turns_goes_with_the_first_one(page):
    _without_layout(page)
    first, second = page.run(TURNS["a tab moved"]), page.run(TURNS["a panel on the page"])
    page.back(second)
    assert LAYOUT in page.entries
    page.back(first)
    assert LAYOUT not in page.entries


def test_a_layout_the_project_had_or_the_user_gave_it_since_stays(page):
    assert LAYOUT in page.entries  # the panels of the fixture were made by hand
    page.back(page.run(TURNS["a tab moved"]))
    assert LAYOUT in page.entries
    _without_layout(page)
    effects = page.run(TURNS["a panel on the page"])
    page.dock._fm_sections.bottom_rail.move("exporting", 0)  # a chip dragged by the user meanwhile
    _flush()
    page.editor.sections_changed()
    page.back(effects)
    assert LAYOUT in page.entries and json.loads(page.entries[LAYOUT])["rails"]["bottom"][0] == "exporting"


def _tiles_set_on_the_page(page):
    page.panels.put_on_page("module_m1", True)
    _flush()
    page.panels._panels_window.board.put_tiles({"m1.w1": {"wide": 7, "high": 9}})
    _flush()


def _columns_chosen(page):
    page.panels.put_on_page("module_m1", True)
    _flush()
    page.panels._panels_window.chosen_layout = "columns"


@pytest.mark.parametrize("set_up", [_tiles_set_on_the_page, _columns_chosen])
@pytest.mark.parametrize("closed", [True, False])
def test_what_the_user_set_in_the_panels_window_stays_once_it_is_empty(page, set_up, closed):
    """Review of 29/12/2026: its tiles went with the layout, the panel being back in the dock when the turn was undone."""
    _without_layout(page)
    first = page.run(TURNS["a panel renamed"])
    set_up(page)
    if closed:
        page.panels._panels_window.hide()
        page.panels._on_window_closed()
    else:
        page.panels.put_on_page("module_m1", False)
    _flush()
    page.back(page.run(TURNS["a tab moved"]))
    page.back(first)
    assert page.shown() == ([], [], ["A", "B", "C"])
    window = json.loads(page.entries[LAYOUT])["window"]
    if set_up is _columns_chosen:
        assert window["layout"] == "columns"
    else:
        assert window["grid"]["items"]["m1.w1"][2:] == [7, 9]


def test_a_turn_done_again_after_the_user_arranged_his_sections_leaves_no_layout_either(page, monkeypatch):
    """The project follows the profile: Undo of the Redo gives back what it showed just before it."""
    from_profile = {"rails": 0}
    monkeypatch.setattr(page.editor, "_profile_now", lambda: {"panels": (), "rails": dict(from_profile), "tools": {}})
    _without_layout(page)
    effects = page.run(TURNS["a panel on the page"])
    page.back(effects)
    assert LAYOUT not in page.entries
    page.dock._fm_sections.bottom_rail.move("exporting", 0)
    _flush()
    page.entries.pop(LAYOUT, None)
    page.editor._state, page.editor._version, from_profile["rails"] = page.editor.capture(), 0, 1
    shown = page.editor.tab_order()
    page.back(effects, undo=False)
    assert LAYOUT in page.entries
    page.back(effects)
    assert LAYOUT not in page.entries and page.editor.tab_order() == shown


def test_the_profile_changed_since_the_turn_keeps_the_layout(page, monkeypatch):
    """What is shown is not what the project would show without it any more."""
    _without_layout(page)
    effects = page.run(TURNS["a tab moved"])
    now = page.editor._profile_now()
    monkeypatch.setattr(page.editor, "_profile_now", lambda: dict(now, rails={"top": ["agent"], "bottom": []}))
    page.back(effects)
    assert LAYOUT in page.entries


def test_what_a_project_showed_is_not_kept_for_the_next_one(page):
    _without_layout(page)
    page.run(TURNS["a tab moved"])
    assert page.editor._found
    page.editor._project_clearing()
    page.editor.project_reloaded()
    assert not page.editor._found
