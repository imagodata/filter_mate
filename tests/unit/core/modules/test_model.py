"""Custom tabs are independent project data, with stable IDs and lossless unknown rows."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import pytest

from core.modules import icons as library, kinds, model

pytestmark = pytest.mark.unit


def tab(title="Zones"):
    return model.make_module([], title)


def row(row_id="m1.w1", **changes):
    return dict(id=row_id, kind="stat", layer_id="L", layer_name="Layer", **changes)


def test_new_modules_get_first_free_ids_and_defaults():
    assert tab() == dict(id="m1", title="Zones", place="bottom", icon="filter_multi.png", rows=[], applied={},
                         layout="groups")
    assert model.make_module([{"id": "m1"}, {"id": "m3"}], "B")["id"] == "m2"
    assert model.make_module([], " x " * 40)["title"] == (" x " * 40).strip()[:24]


def test_a_new_panel_takes_no_id_of_a_panel_gone():
    """An Undo of the agent brings a panel back under its id."""
    modules = [dict(model.make_module([], "A"), rows=[row("m1.w1")])]
    assert model.make_module(modules, "B", retired=("m2", "m3", "m5"))["id"] == "m4"
    copied = model.copy_module(modules, "m1", "B", retired={"m2"})
    assert copied["id"] == "m3" and [item["id"] for item in copied["rows"]] == ["m3.w1"]


def test_copying_a_tab_owns_new_ids_but_no_filters_or_history():
    original = dict(tab(), rows=[row(), {"id": "m1.w2", "kind": "future", "data": {"x": [1]}}],
                    applied={"L": {"print": "before", "conditions": ["x"]}}, applied_settings="a" * 16)
    before = deepcopy(original)
    copied = model.copy_module([original], "m1", "Other objects")
    assert copied["id"] == "m2" and copied["title"] == "Other objects"
    assert [r["id"] for r in copied["rows"]] == ["m2.w1", "m2.w2"]
    assert not copied["applied"] and "applied_settings" not in copied
    copied["rows"][1]["data"]["x"].append(2)
    assert original == before


def test_moving_a_row_keeps_settings_and_filter_ownership_without_modifying_input():
    source = dict(tab(), rows=[row(), dict(id="m1.w2", kind="future", data={"kept": [1]})],
                  applied={"L": {"print": "before", "conditions": ["x"]}}, applied_settings="a" * 16)
    target = model.make_module([source], "Other")
    modules = [source, target]
    before = deepcopy(modules)
    reordered = model.moved_row(modules, "m1.w2", "m1", 0)
    assert [r["id"] for r in reordered[0]["rows"]] == ["m1.w2", "m1.w1"]
    moved = model.moved_row(modules, "m1.w2", "m2", 0)
    assert moved[1]["rows"] == [dict(id="m2.w1", kind="future", data={"kept": [1]})]
    assert moved[0]["applied"] == source["applied"] and moved[0]["applied_settings"] == "a" * 16
    assert moved[1]["applied"] == {} and modules == before


def test_a_row_moved_to_another_panel_is_told_by_its_two_ids_and_nothing_else_is():
    chart = kinds.get("chart").make(dict(id="m1.w2", kind="chart", layer_id="L", layer_name="Layer", field="kind",
                                         title="Kinds"))
    source = dict(tab(), rows=[row(), chart, row("m1.w3", title="Count")])
    target = dict(model.make_module([source], "Other"), rows=[row("m2.w1", title="There")])
    modules = model.settled(model.with_module(model.with_module([], source), target))  # as a project keeps them
    moved = model.settled(model.moved_row(modules, "m1.w2", "m2", 0))
    assert model.renamed_rows(modules, moved) == {"m1.w2": "m2.w2"}
    assert model.renamed_rows(moved, modules) == {"m2.w2": "m1.w2"}  # Undo: back under its id of before
    assert model.renamed_rows(modules, modules) == {}
    assert model.renamed_rows(modules, model.moved_row(modules, "m1.w2", "m1", 0)) == {}  # another place, its panel
    # Removed, and another made elsewhere: not the same widget
    other = model.with_row(model.without_row(modules, "m1.w2"), "m2", dict(chart, id="m2.w2", title="Others"))
    assert model.renamed_rows(modules, other) == {}
    # Two rows that are the same but for their ids: which went where cannot be told, neither is followed
    twins = [dict(source, rows=[row(), row("m1.w2")]), dict(target, rows=[])]
    both = [dict(source, rows=[]), dict(target, rows=[row("m2.w1"), row("m2.w2")])]
    assert model.renamed_rows(twins, both) == {}
    one = [dict(source, rows=[row("m1.w2")]), dict(target, rows=[row("m2.w1")])]
    assert model.renamed_rows(twins, one) == {"m1.w1": "m2.w1"}  # one of the twins went: the one no longer there
    for wrong in (None, [], [None], [{"rows": None}], [{"rows": [None, {"id": 3}, {"kind": "stat"}]}]):
        assert model.renamed_rows(wrong, modules) == {} and model.renamed_rows(modules, wrong) == {}


def test_move_refuses_a_full_destination_or_a_duplicate_filter_field():
    base = dict(id="m1.w1", kind="range", layer_id="L", field="n", title="N", layer_name="Layer")
    first = model.with_row([tab()], "m1", kinds.get("range").make(base, minimum=0, maximum=10))[0]
    second = model.copy_module([first], "m1", "Copy")
    with pytest.raises(model.ModuleError, match="already filters"):
        model.moved_row([first, second], "m1.w1", "m2", 0)
    second["rows"] = [dict(row(f"m2.w{n}")) for n in range(1, 13)]
    with pytest.raises(model.ModuleError, match="12"):
        model.moved_row([first, second], "m1.w1", "m2", 0)


def test_the_criteria_stamp_survives_a_project_roundtrip_and_unrelated_edits():
    modules = model.with_module([], dict(tab(), applied_settings="abcdef1234567890"))
    modules = model.changed_module(modules, "m1", title="Renamed")
    restored, _version = model.parse(model.dumps(modules))
    assert restored[0]["applied_settings"] == "abcdef1234567890"
    assert "applied_settings" not in model.with_module([], dict(tab(), applied_settings="bad"))[0]


@pytest.mark.parametrize("changes", [{"title": "  "}, {"title": None}, {"place": "left"},
                                      {"icon": "../secret.png"}, {"icon": "/filter.png"}])
def test_invalid_module_options_are_refused(changes):
    with pytest.raises(model.ModuleError):
        model.make_module([], **dict({"title": "Zones"}, **changes))


def test_module_and_row_limits_apply_to_additions_but_not_replacements():
    most = model.MAX_MODULES
    modules = [dict(tab(str(n)), id=f"m{n}") for n in range(1, most + 1)]
    with pytest.raises(model.ModuleError, match=str(most)):
        model.make_module(modules, "One more")
    assert len(model.with_module(modules, dict(modules[0], title="Changed"))) == most
    with pytest.raises(model.ModuleError, match=str(most)):
        model.with_module(modules, dict(tab(), id=f"m{most + 1}"))
    full = dict(tab(), rows=[row(f"m1.w{n}") for n in range(1, 13)])
    with pytest.raises(model.ModuleError, match="12"):
        model.with_row([full], "m1", row("m1.w13"))
    assert len(model.with_row([full], "m1", row("m1.w1", title="Changed"))[0]["rows"]) == 12


def test_row_ids_and_history_names_are_scoped_to_the_module():
    assert model.new_row_id(dict(tab(), id="m2", rows=[row("m2.w1"), row("m2.w3")])) == "m2.w2"
    assert model.section_key("m2") == "module_m2"
    assert model.history_key("m2") == "filtermate_module:m2"
    for bad in ("", "../m1", "m0", "m1.extra"):
        with pytest.raises(model.ModuleError):
            model.section_key(bad)
    for bad in ("w1", "m2.w1", "m1.w0", "m1.w1.extra"):
        with pytest.raises(model.ModuleError):
            model.with_row([tab()], "m1", row(bad))


def test_known_rows_use_registry_cleaner_and_row_defaults(monkeypatch):
    kind = kinds.get("stat")
    called = []

    def clean(stored, base):
        called.append(stored["id"])
        return kind.clean(stored, base)
    monkeypatch.setitem(kinds._KINDS, "stat", replace(kind, clean=clean))
    modules = model.with_row([tab()], "m1", row())
    saved = modules[0]["rows"][0]
    assert called == ["m1.w1"]
    assert saved["on"] is True and saved["icon"] == "identify_alt.png" and saved["aggregate"] == "count"
    changed = model.replaced_row(modules, dict(saved, on=False, icon="zoom.png"))
    assert changed[0]["rows"][0]["on"] is True  # a count has no key in a panel: nothing would turn it on again
    assert changed[0]["rows"][0]["icon"] == "zoom.png"


def test_a_malformed_known_row_is_dropped_on_read_but_refused_on_edit():
    invalid = dict(row(), kind="range", field="n", minimum=0, maximum="bad")
    stored = dict(tab(), rows=[invalid, row("m1.w2")])
    parsed, version = model.parse(json.dumps(dict(version=1, modules=[stored])))
    assert version == 1 and [r["id"] for r in parsed[0]["rows"]] == ["m1.w2"]
    with pytest.raises(model.ModuleError):
        model.with_row([tab()], "m1", invalid)


def test_unknown_kind_survives_unrelated_edits_and_serialization_exactly():
    unknown = {"id": "m1.w1", "kind": "from_the_future", "x": {"nested": [1, False, None]}, "on": "future"}
    modules, version = model.parse(json.dumps(dict(version=1, modules=[dict(tab(), rows=[unknown])])))
    assert version == 1 and modules[0]["rows"] == [unknown]
    modules = model.changed_module(modules, "m1", title="Other")
    modules = model.with_row(modules, "m1", row("m1.w2"))
    assert json.loads(model.dumps(modules))["modules"][0]["rows"][0] == unknown


@pytest.mark.parametrize("text", ["", "{", "[]", "null", "true", '{"version": true, "modules": []}',
                                  '{"version": "1", "modules": []}', '{"version": 1, "modules": {}}'])
def test_unreadable_values_have_no_modules_or_version(text):
    assert model.parse(text) == ([], 0)


def test_newer_versions_are_identified_without_interpreting_their_modules():
    assert model.parse('{"version": 3, "modules": [{"id": "m1"}]}') == ([], 3)
    assert model.parse('{"version": 3}') == ([], 3)


def test_nonfinite_json_and_excessive_nesting_do_not_break_project_reading():
    assert model.parse('{"version": 1, "modules": [NaN]}') == ([], 0)
    assert model.parse("[" * 2000 + "]" * 2000) == ([], 0)
    unknown = {"id": "m1.w1", "kind": "future", "value": "end"}
    for _ in range(600):
        unknown["value"] = {"nested": unknown["value"]}
    # json.loads can read more levels than deepcopy: valid future data must still survive unrelated edits.
    modules, version = model.parse(json.dumps({"version": 1, "modules": [dict(tab(), rows=[unknown])]}))
    assert version == 1 and modules[0]["rows"] == [unknown]
    changed = model.changed_module(modules, "m1", title="Other")
    assert json.loads(model.dumps(changed))["modules"][0]["rows"] == [unknown]
    with pytest.raises(model.ModuleError):
        model.dumps([dict(tab(), rows=[dict(row(), value=float("nan"))])])


def test_reading_deduplicates_ids_and_discards_foreign_rows():
    first = dict(tab(), rows=[row(), row(), row("m2.w1"), row("bad"), None])
    modules, _version = model.parse(json.dumps(dict(version=1, modules=[None, first, first, dict(tab(), id="../m1")])))
    assert len(modules) == 1 and [r["id"] for r in modules[0]["rows"]] == ["m1.w1"]


def test_stored_limits_are_observed_and_invalid_icons_cannot_be_paths():
    modules = [dict(tab(), id=f"m{n}", icon="../private.png", rows=[row(f"m{n}.w{r}") for r in range(1, 15)])
               for n in range(1, model.MAX_MODULES + 3)]
    read, _ = model.parse(json.dumps(dict(version=1, modules=modules)))
    assert len(read) == model.MAX_MODULES and all(len(m["rows"]) == 12 for m in read)
    assert all(m["icon"] == model.DEFAULT_ICON for m in read)


def test_modules_and_rows_can_be_reordered_and_replaced_without_mutating_the_inputs():
    modules = [tab("A")]
    modules.append(model.make_module(modules, "B"))
    original = deepcopy(modules)
    moved = model.changed_module(modules, "m2", place="top", position=0)
    assert [(m["id"], m["place"]) for m in moved] == [("m2", "top"), ("m1", "bottom")]
    assert modules == original
    rows = model.with_row(modules, "m1", row())
    rows = model.with_row(rows, "m1", row("m1.w2"), position=0)
    assert [r["id"] for r in rows[0]["rows"]] == ["m1.w2", "m1.w1"]
    module, found = model.find_row(rows, "m1.w1")
    changed = model.replaced_row(rows, dict(found, title="Renamed"))
    assert changed[0]["rows"][1]["title"] == "Renamed" and rows[0]["rows"][1]["title"] == ""
    removed = model.without_row(rows, "m1.w1")
    assert len(removed[0]["rows"]) == 1 and len(rows[0]["rows"]) == 2
    assert [m["id"] for m in model.without_module(rows, "m1")] == ["m2"]
    # Even nested applied/unknown data of the returned values cannot mutate the saved state.
    module["rows"].clear()
    assert len(rows[0]["rows"]) == 2
    assert model.with_module(rows, dict(rows[0], title="new"))[0]["title"] == "new"


def test_applied_filters_survive_edits_and_round_trip_without_aliasing():
    applied = {"L": {"print": "abc", "conditions": ['"n" > 5']}}
    modules = [dict(tab(), applied=applied)]
    changed = model.changed_module(modules, "m1", title="A")
    changed[0]["applied"]["L"]["conditions"].append("other")
    assert applied["L"]["conditions"] == ['"n" > 5']
    assert model.parse(model.dumps(modules)) == (modules, 1)


def test_what_a_spatial_pass_left_is_kept_by_the_fingerprints_of_its_conditions():
    """``left`` held the whole subset the engine left (thousands of ids): its conditions by fingerprint now (I4)."""
    ids = '"fid" IN (' + ", ".join(str(n) for n in range(5000)) + ")"
    left = f'("a" = 1) AND ({ids})'
    prints = [model.fingerprint('"a" = 1'), model.fingerprint(ids)]
    stamp = {"print": "abc", "conditions": [], "spatial": True, "base": '"a" = 1'}
    older = [dict(tab(), applied={"L": dict(stamp, left=left)})]  # kept before 10/12/2026: read, then written short
    read = model.parse(model.dumps(older))[0]
    assert read[0]["applied"]["L"]["left"] == prints and ids not in model.dumps(read)
    newer = [dict(tab(), applied={"L": dict(stamp, left=prints)})]
    assert model.parse(model.dumps(newer))[0] == newer
    for damaged in ([], ["not a print"], [1], "", 7):
        assert "left" not in model.parse(model.dumps([dict(tab(), applied={"L": dict(stamp, left=damaged)})]))[0][
            0]["applied"]["L"]


def test_missing_targets_and_invalid_positions_report_module_errors():
    for call in (lambda: model.changed_module([tab()], "m2", title="A"),
                 lambda: model.without_module([tab()], "m2"),
                 lambda: model.without_row([tab()], "m1.w1"),
                 lambda: model.replaced_row([tab()], row()),
                 lambda: model.with_row([tab()], "m2", row("m2.w1")),
                 lambda: model.changed_module([tab()], "m1", position=-1),
                 lambda: model.changed_module([tab()], "m1", position=True)):
        with pytest.raises(model.ModuleError):
            call()


def test_icons_are_an_explicit_sorted_allowlist_of_file_names():
    assert model.ICONS == tuple(sorted(set(model.ICONS)))
    icons = Path(__file__).resolve().parents[4] / "icons"
    assert all("/" not in name and (name.endswith(".svg") or (icons / name).is_file()) for name in model.ICONS)


def test_the_icons_offered_are_eight_by_theme_and_no_icon_of_a_saved_project_is_lost():
    assert all(len(names) == 8 for _theme, names in library.THEMES)
    assert len(library.OFFERED) == len(set(library.OFFERED)) == 80 and not set(library.OFFERED) & set(library.KEPT)
    # The names versions 5.1 let a panel store: never taken out of the list, or the panel would lose its icon.
    before = """add add_multi auto_layer_black auto_layer_white buffer_type buffer_value centroid datatype export filter
        filter_multi folder_black folder_white geo_predicates history icon identify identify_alt layer layers link logo
        map_black map_white old parameters pointing_black pointing_white projection_black projection_white qfield redo
        reset_properties save save_properties select_black selection_white styles_black styles_white track undo unfilter
        zip zoom zoom_alt1""".split()
    assert len(before) == 45 and {name + ".png" for name in before} <= set(model.ICONS)
    assert set(library.SAME_DRAWING) <= set(library.KEPT) and set(library.SAME_DRAWING.values()) <= set(library.OFFERED)
    assert len(library.WORDS) == 80 and library.file_name("parcel") == "theme_parcel.svg"
    assert library.file_name("map") == "map_black.png" and library.file_name("zip.png") == "zip.png"
    kept = model.make_module([], "Zones", "bottom", "old.png")
    assert kept["icon"] == "old.png" and library.shown_name("old.png") == "old.png"


def test_the_model_imports_without_qgis_or_qt():
    core = Path(__file__).resolve().parents[4] / "core"  # then the repository root: core/domain imports filtermate_core
    result = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(core)!r}); "
                             f"sys.path.append({str(core.parent)!r}); "
                             "from modules import model; assert 'qgis' not in sys.modules; "
                             "assert model.make_module([], 'A')['id'] == 'm1'"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_panel_layout_is_project_data_and_copies_keep_the_presentation():
    grouped = model.make_module([], "Zones", layout="groups")
    modules = model.with_module([], grouped)
    assert model.parse(model.dumps(modules))[0] == modules
    copied = model.copy_module(modules, "m1", "Copy")
    assert copied["layout"] == "groups"
    rows = model.changed_module(modules, "m1", layout="rows")
    assert rows[0].get("layout", "rows") == "rows" and grouped["layout"] == "groups"
    with pytest.raises(model.ModuleError):
        model.changed_module(modules, "m1", layout="unknown")
    with pytest.raises(model.ModuleError):
        model.with_module(modules, dict(grouped, layout="unknown"))


def test_model_keeps_the_base_of_applied():
    applied = {"L": {"print": "abc", "conditions": ['"n" > 5'], "base": '"k" = 1'},
               "S": {"print": "def", "conditions": [], "spatial": True, "base": ""},
               "O": {"print": "ghi", "conditions": ['"n" > 5']}}
    modules = [dict(tab(), applied=applied)]
    assert model.parse(model.dumps(modules)) == (modules, 1)
    odd = dict(applied, L=dict(applied["L"], base=3))
    assert "base" not in model.parse(model.dumps([dict(tab(), applied=odd)]))[0][0]["applied"]["L"]


def test_model_keeps_what_a_spatial_pass_left():
    applied = {"T": {"print": "abc", "conditions": [], "spatial": True, "base": "",
                     "left": [model.fingerprint('"fid" IN (1, 2)')]}}
    modules = [dict(tab(), applied=applied)]
    assert model.parse(model.dumps(modules)) == (modules, 1)
    text = dict(applied, T=dict(applied["T"], left='"fid" IN (1, 2)'))  # the text, as kept before 10/12/2026
    assert model.parse(model.dumps([dict(tab(), applied=text)])) == (modules, 1)
    odd = dict(applied, T=dict(applied["T"], left=["x"]))
    assert "left" not in model.parse(model.dumps([dict(tab(), applied=odd)]))[0][0]["applied"]["T"]


def test_a_panel_that_applies_by_itself_is_project_data_older_versions_still_read():
    plain = tab()
    assert "auto" not in plain and "auto" not in model.dumps([plain])  # a panel that never asked: written as before
    modules = model.changed_module([plain], "m1", auto=True)
    assert modules[0]["auto"] is True and "auto" not in plain
    assert model.parse(model.dumps(modules)) == (modules, model.FIRST_VERSION)
    assert model.copy_module(modules, "m1", "Copy")["auto"] is True
    assert model.make_module([], "Zones", auto=True)["auto"] is True
    assert "auto" not in model.changed_module(modules, "m1", auto=False)[0]
    assert model.changed_module(modules, "m1", title="Other")[0]["auto"] is True  # other edits keep it
    with pytest.raises(model.ModuleError):
        model.changed_module(modules, "m1", auto="yes")
    with pytest.raises(model.ModuleError):
        model.with_module([], dict(plain, auto=1))
    # Read leniently: only a true boolean turns it on.
    for stored in ("yes", 1, None, False):
        text = json.dumps({"version": 1, "modules": [dict(plain, auto=stored)]})
        assert "auto" not in model.parse(text)[0][0]
    # The format version is unchanged: a version that does not know the key keeps the panel and leaves the key.
    assert json.loads(model.dumps(modules))["version"] == 1


def test_applying_by_itself_is_no_change_to_apply():
    from core.modules.apply_plan import settings
    assert settings(model.changed_module([tab()], "m1", auto=True)[0]) == settings(tab())


def test_rows_take_back_the_choices_of_an_earlier_step_only_where_their_definition_is_the_same():
    base = dict(id="m1.w1", kind="range", layer_id="L", layer_name="Layer", title="Depth", field="n")
    earlier = model.with_row([tab()], "m1", dict(kinds.get("range").make(base, minimum=0, maximum=10), low=2))
    earlier = model.with_row(earlier, "m1", row("m1.w2"))[0]
    now = deepcopy(earlier)
    now["rows"][0].update(low=7, high=9, on=False, title="Depth now", collapsed=True)
    now["rows"].append(row("m1.w3"))
    restored = model.with_choices(now, earlier["rows"])
    first = restored["rows"][0]
    assert (first["low"], first["high"], first["on"]) == (2, 10, True)  # the choice of the earlier step
    assert first["title"] == "Depth now" and first["collapsed"] is True  # what only shows it stays
    assert restored["rows"][1:] == now["rows"][1:] and now["rows"][0]["low"] == 7  # a copy; a new row as it is
    edited = deepcopy(now)
    edited["rows"][0]["field"] = "m"  # edited since: keeps what it holds
    assert model.with_choices(edited, earlier["rows"])["rows"][0] == edited["rows"][0]


def test_a_spatial_filter_takes_back_the_layers_ticked_at_an_earlier_step():
    """The layers to filter are ticked in the row, as a choice is made in it (20/12/2026). Kept as ticked since, Undo
    in a panel that filters by itself left the row on layers it no longer filtered: the next choice filtered them
    again."""
    from core.modules.spatial import make_spatial
    base = dict(id="m1.w1", kind="spatial", layer_id="Z", layer_name="Zones", title="Zones", field="")
    one = [dict(layer_id="roads", layer_name="Roads", centroid=False)]
    two = one + [dict(layer_id="plots", layer_name="Plots", centroid=True)]
    earlier = dict(make_spatial(base, key="id", targets=one), chosen=[3])
    now = dict(tab(), rows=[dict(make_spatial(base, key="id", targets=two), chosen=[3, 4], title="Around")])
    back = model.with_choices(now, [earlier])["rows"][0]
    assert back["targets"] == one and back["chosen"] == [3] and back["title"] == "Around"
    assert now["rows"][0]["targets"] == two  # a copy
    none = dict(earlier, targets=[])
    assert model.with_choices(now, [none])["rows"][0]["targets"] == []  # none ticked then: none now
    edited = dict(now, rows=[dict(now["rows"][0], key="name")])  # edited since: keeps what it holds
    assert model.with_choices(edited, [earlier])["rows"][0]["targets"] == two


def test_zooming_to_the_result_is_project_data_older_versions_still_read():
    plain = tab()
    assert "zoom" not in plain and "zoom" not in model.dumps([plain])  # a panel that never asked: written as before
    modules = model.changed_module([plain], "m1", zoom=True)
    assert modules[0]["zoom"] is True and "zoom" not in plain
    assert model.parse(model.dumps(modules)) == (modules, model.FIRST_VERSION)
    assert model.copy_module(modules, "m1", "Copy")["zoom"] is True
    assert model.make_module([], "Zones", zoom=True)["zoom"] is True
    assert "zoom" not in model.changed_module(modules, "m1", zoom=False)[0]
    both = model.changed_module(modules, "m1", auto=True)[0]
    assert both["zoom"] is True and both["auto"] is True  # the two options stand apart
    with pytest.raises(model.ModuleError):
        model.changed_module(modules, "m1", zoom="yes")
    with pytest.raises(model.ModuleError):
        model.with_module([], dict(plain, zoom=1))
    for stored in ("yes", 1, None, False):
        text = json.dumps({"version": 1, "modules": [dict(plain, zoom=stored)]})
        assert "zoom" not in model.parse(text)[0][0]
    assert json.loads(model.dumps(modules))["version"] == 1
    from core.modules.apply_plan import settings
    assert settings(modules[0]) == settings(plain)  # no change to apply


def test_the_neutral_panel_chooses_nothing_and_keeps_what_only_shows_or_defines_a_row():
    from core.modules.spatial import CUSTOM, make_spatial
    ranged = dict(kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", layer_name="Layer",
                                                title="Depth", field="n"), minimum=0, maximum=10),
                  low=2, high=7, collapsed=True)
    listed = dict(kinds.get("values").make(dict(id="m1.w2", kind="values", layer_id="L", layer_name="Layer",
                                                 title="Type", field="t"), values=["a", "b", None]),
                  chosen=["a"], on=False)
    base = dict(kind="spatial", layer_id="Z", layer_name="Zones", title="Zone", field="")
    picked = dict(make_spatial(dict(base, id="m1.w3"), key="id", targets=[dict(layer_id="L", layer_name="L")]),
                  chosen=[12])
    custom = dict(make_spatial(dict(base, id="m1.w4"), mode=CUSTOM, expression='"n" > 1', key="id",
                               targets=[dict(layer_id="L", layer_name="L")]))
    chart = dict(id="m1.w5", kind="chart", layer_id="L", applied_pick={"values": ["a"]}, picked={"values": ["a"]})
    unknown = dict(id="m1.w6", kind="future", chosen=[1])
    panel = dict(tab(), rows=[ranged, listed, picked, custom, chart, unknown], applied={"L": {"print": "x"}})
    before = deepcopy(panel)

    rows = model.neutral(panel)["rows"]

    assert (rows[0]["low"], rows[0]["high"], rows[0]["collapsed"]) == (0, 10, True)
    assert rows[1]["chosen"] == ["a", "b", None] and rows[1]["on"] is False  # every value; a row off stays off
    assert rows[2]["chosen"] == []
    assert rows[3] == custom  # its expression defines the row: kept
    assert "applied_pick" not in rows[4] and rows[4]["picked"] == {"values": ["a"]}
    assert rows[5] == unknown
    assert panel == before  # a copy
    assert model.neutral(model.neutral(panel)) == model.neutral(panel)


def test_the_button_of_a_row_says_what_its_widget_does_unless_an_icon_was_chosen():
    def stored(kind, **settings):
        return dict(id="m1.w1", kind=kind, icon=kinds.get(kind).icon, **settings)
    assert model.row_icon(stored("range")) == "widget_range.svg"
    assert model.row_icon(stored("values")) == "widget_values.svg"
    assert [model.row_icon(stored("chart", mode="categories", shape=shape)) for shape in ("", "bars", "columns", "pie")] \
        == ["chart_bars.svg", "chart_bars.svg", "chart_columns.svg", "chart_pie.svg"]
    assert model.row_icon(stored("chart", mode="histogram")) == "chart_histogram.svg"
    assert model.row_icon(stored("spatial")) == "layers.png"
    # An icon picked in the grid is kept; one no version knows, or a row of no known kind, falls back.
    assert model.row_icon(dict(stored("values"), icon="zoom.png")) == "zoom.png"
    assert model.row_icon(dict(stored("values"), icon="../secret.png")) == "widget_values.svg"
    assert model.row_icon({"kind": "unknown", "icon": "zoom.png"}) == "zoom.png"
    assert model.row_icon({"kind": "unknown"}) == model.DEFAULT_ICON


def test_an_icon_picked_for_a_row_is_always_the_one_shown():
    for kind in kinds.names():
        row = dict(id="m1.w1", kind=kind, icon=kinds.get(kind).icon)
        for name in library.OFFERED:
            shown = model.row_icon(dict(row, icon=model.icon_to_store(row, name)))
            assert library.shown_name(shown) == name, (kind, name)
    # The picture of the widget itself gives the icon back to the widget: a chart made a pie then shows a pie.
    chart = dict(id="m1.w1", kind="chart", icon="zoom.png", mode="categories", shape="bars")
    chart["icon"] = model.icon_to_store(chart, "chart_bars.svg")
    assert chart["icon"] == kinds.get("chart").icon
    assert model.row_icon(dict(chart, shape="pie")) == "chart_pie.svg"
    assert model.icon_to_store(chart, "identify.png") == "identify.png"
    assert model.icon_to_store({"kind": "unknown"}, "zoom.png") == "zoom.png"
