# -*- coding: utf-8 -*-
"""
init_env_vars(): the help button opens the site there is.

2026-12-27: a profile written by FilterMate 5.1.4 or earlier keeps its default address, imagodata.github.io, and
the migration replaced only an address that does not end with index.html, which this one does. It replaced so the
address of a user (2026-12-28, review): only nothing and the former site are replaced now.
"""
import json

import pytest

from tests.unit import test_config_corrupt_backup as _corrupt_backup

pytestmark = pytest.mark.unit

config_module = _corrupt_backup.config_module  # same fixture: config.py with QGIS stubbed
SITE = "https://www.filtermate.cloud/index.html"


@pytest.mark.parametrize("saved, opened", [
    ("https://imagodata.github.io/filter_mate/index.html", SITE),  # the default from 4.9.2 to 5.1.4
    ("https://sducournau.github.io/filter_mate/index.html", SITE),
    ("https://imagodata.github.io/filter_mate/", SITE),
    ("", SITE),
    (SITE, SITE),
    ("https://sig.example.org/filtermate/index.html", "https://sig.example.org/filtermate/index.html"),  # their own
    ("https://sig.example.org/aide/", "https://sig.example.org/aide/"),  # 2026-12-28: replaced at every start
])
def test_the_address_of_the_help_page(config_module, saved, opened):
    config = {"APP": {"DOCKWIDGET": {}, "OPTIONS": {"GITHUB_PAGE": {"value": saved}}}}
    config_module.profile_config.parent.mkdir(parents=True, exist_ok=True)
    config_module.profile_config.write_text(json.dumps(config), encoding="utf-8")
    config_module.init_env_vars()
    in_memory = config_module.ENV_VARS["CONFIG_DATA"]
    on_disk = json.loads(config_module.profile_config.read_text(encoding="utf-8"))
    for data in (in_memory, on_disk):
        assert data["APP"]["OPTIONS"]["GITHUB_PAGE"]["value"] == opened
