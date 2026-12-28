# -*- coding: utf-8 -*-
"""
A profile of FilterMate 5.1.4 opened by this version: nothing is lost, nothing goes back to its default in silence.

2026-12-27: nothing checked it, and 5.2.0 is the first version since. ``tests/fixtures/profile_5_1_4`` was written by
5.1.4 itself, in QGIS 3.44: config.json (nine options changed), base.sql (filterMate_db.sqlite, as SQL), town.qgs (the
project), held.json (what its panel showed of them). ``{WORK}`` stands for the folder they were written in.
``tests/qgis_headless/check_profile_of_5_1_4.py`` opens them with the complete plugin.

What 5.2.0 changes on purpose is in ``CHANGED``: another option that does not come through is a loss.
"""
import copy
import json
from pathlib import Path
import sqlite3

import pytest

from tests.unit import test_config_corrupt_backup as _corrupt_backup
from tests.unit.adapters.test_database_manager_saved_as import Computer
from tests.unit.adapters.test_database_manager_unsaved_project import Variables
from tests.unit.adapters.test_purge_stale_projects import _load_database_manager
from tests.unit.core.domain.test_favorites_manager_persistence import _load_favorites_module

pytestmark = pytest.mark.unit

config_module = _corrupt_backup.config_module  # same fixture: config.py with QGIS stubbed
PROFILE = Path(__file__).resolve().parents[1] / "fixtures" / "profile_5_1_4"
HELD = json.loads((PROFILE / "held.json").read_text(encoding="utf-8"))
TOOLS = "APP.DOCKWIDGET.EXPLORING_TOOLS."
# An empty list was the default of 5.1.4: the rail shows as many tools for each kind of layer since. One that names a
# tool is a choice, and stays (_migrate_config, 0d).
CHANGED = {TOOLS + "raster_hidden": "similar, reset", TOOLS + "point_cloud_hidden": "zone, reset"}
# The folder of the profile, and the address of the site (tests/unit/test_config_help_page.py)
NOT_THE_USERS = ("APP.OPTIONS.APP_SQLITE_PATH", "APP.OPTIONS.GITHUB_PAGE")
TABLES = ("fm_project_layers_properties", "fm_subset_history", "fm_favorites", "fm_favorites_project_files")


def options(config, place=""):
    """``{path: the dict that holds the value}`` of every option of a configuration."""
    found = {}
    for key, node in config.items():
        if isinstance(node, dict):
            path = f"{place}.{key}" if place else key
            found.update({path: node} if "value" in node else options(node, path))
    return found


def values(config):
    return {path: node["value"] for path, node in options(config).items() if path not in NOT_THE_USERS}


def another(node):
    """A value of an option that is not the one it has."""
    value = node["value"]
    if node.get("choices"):
        return next(choice for choice in node["choices"] if choice != value)
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value - 1 if node.get("max") == value else value + 1
    return "set by the user"


def opened(module, config):
    """``(the configuration in memory, the one on disk)`` once this version started on ``config``."""
    module.profile_config.parent.mkdir(parents=True, exist_ok=True)
    module.profile_config.write_text(json.dumps(config), encoding="utf-8")
    module.init_env_vars()
    return module.ENV_VARS["CONFIG_DATA"], json.loads(module.profile_config.read_text(encoding="utf-8"))


@pytest.fixture
def written():
    return json.loads((PROFILE / "config.json").read_text(encoding="utf-8"))


def test_the_options_of_5_1_4_are_kept(config_module, written):
    before = values(written)
    assert len(before) > 100
    for config in opened(config_module, written):
        after = values(config)
        assert {path: after.get(path) for path in before if after.get(path) != before[path]} == CHANGED
        assert after[TOOLS + "vector_hidden"] == "identify"  # chosen: not « reset », the default of this version
    assert not [path for path in config_module.profile_config.parent.iterdir() if ".corrupt-" in path.name]


def test_whatever_the_user_had_changed_is_kept(config_module, written):
    """Each option of 5.1.4, set to another value than the one it had."""
    for path, node in options(written).items():
        if path not in NOT_THE_USERS:
            node["value"] = another(node)
    before = values(written)
    for config in opened(config_module, copy.deepcopy(written)):
        after = values(config)
        assert {path: (value, after.get(path)) for path, value in before.items() if after.get(path) != value} == {}
        refused = {path: node["value"] for path, node in options(config).items()
                   if path in before and node.get("choices") and node["value"] not in node["choices"]}
        assert refused == {}  # a choice 5.1.4 offered that this version does not


def test_what_the_project_exports_by_default_is_kept(config_module, written):
    in_memory, _on_disk = opened(config_module, written)
    assert in_memory["CURRENT_PROJECT"].get("EXPORTING") == written["CURRENT_PROJECT"].get("EXPORTING")


def test_the_second_start_changes_nothing(config_module, written):
    opened(config_module, written)
    first = config_module.profile_config.read_bytes()
    config_module.init_env_vars()
    assert config_module.profile_config.read_bytes() == first


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """The computer 5.1.4 was on, with its database."""
    computer = Computer.__new__(Computer)
    computer.module, computer.path = _load_database_manager(), str(tmp_path / "filterMate_db.sqlite")
    monkeypatch.setattr(computer.module, "QgsExpressionContextUtils", Variables)
    computer.config = {"CURRENT_PROJECT": {}}
    base = sqlite3.connect(computer.path)
    base.executescript((PROFILE / "base.sql").read_text(encoding="utf-8").replace("{WORK}", "/work"))
    # The filters of a layer 5.1.4 filtered by a view of PostgreSQL: it wrote none for the layers of this profile
    layer_id = HELD["layers"]["buildings"]["layer_id"]
    base.executemany("INSERT INTO fm_subset_history VALUES (?, datetime(), ?, ?, 'quarters', ?, ?)", [
        (f"step {step}", HELD["project_uuid"], layer_id, step, f'"fid" IN (SELECT "fid" FROM step_{step})') for step in (1, 2)])
    base.commit()
    base.close()
    return computer


def lost(then, now):
    """What ``then`` held that ``now`` does not. A key added is no loss: the name of a layer, as its favorite is read."""
    return {key: value for key, value in then.items() if key not in now
            or (lost(value, now[key]) if isinstance(value, dict) and isinstance(now[key], dict) else value != now[key])}


def rows(computer):
    return {table: sorted(computer.sql(f"SELECT * FROM {table}"), key=repr) for table in TABLES}


def test_the_project_is_known_with_all_that_was_kept_of_it(computer):
    before = rows(computer)
    assert all(before.values()), {table: len(found) for table, found in before.items()}
    kept = computer.sql("SELECT project_settings FROM fm_projects WHERE project_id = ?", (HELD["project_uuid"],))
    projects = computer.sql("SELECT project_id FROM fm_projects ORDER BY project_id")
    assert computer.opens("/work/town.qgs").project_uuid == HELD["project_uuid"]
    assert computer.config["CURRENT_PROJECT"] == json.loads(kept[0][0])
    assert computer.config["CURRENT_PROJECT"]["EXPORTING"]["STYLES_TO_EXPORT"] == "SLD"
    assert rows(computer) == before
    assert computer.sql("SELECT project_id FROM fm_projects ORDER BY project_id") == projects


def test_the_favorites_are_read_with_their_usage(computer):
    computer.opens("/work/town.qgs")
    before = rows(computer)
    favorites = _load_favorites_module().FavoritesManager(computer.path, HELD["project_uuid"])

    def told(found):
        return sorted((json.loads(json.dumps(favorite.to_dict(), default=str)) for favorite in found), key=lambda one: one["name"])

    assert [one["name"] for one in told(favorites.get_all_favorites())] == ["Everywhere", "Quarter 5", "Two quarters"]
    for kind, now in (("favorites", favorites.get_all_favorites()), ("global_favorites", favorites.get_global_favorites())):
        then = sorted(HELD[kind], key=lambda one: one["name"])
        assert len(then) == len(now) and [lost(*pair) for pair in zip(then, told(now))] == [{}] * len(then)
    assert max(one["use_count"] for one in told(favorites.get_all_favorites())) == 3
    assert rows(computer) == before  # and read only
