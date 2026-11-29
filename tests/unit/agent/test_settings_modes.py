# -*- coding: utf-8 -*-
"""The mode of the chat in the settings of QGIS (5.1.4): the pair an older version reads, the migration of a profile
of 5.1.3, and the sources the chat gives its policy."""
from types import SimpleNamespace

import pytest

from .test_settings_no_free_quota import _Host, agent_settings, chat_controller, fake_qgs_settings  # noqa: F401

pytestmark = pytest.mark.unit

MODE, LEVEL = "filter_mate/agent/mode", "filter_mate/agent/autonomy"


@pytest.mark.parametrize("stored, posture", [
    ({}, "act"),  # a new profile
    ({MODE: "act", LEVEL: "autonomous"}, "auto"),
    ({MODE: "act", LEVEL: "standard"}, "act"),
    ({MODE: "act", LEVEL: "careful"}, "propose"),
    ({MODE: "act", LEVEL: "advisor"}, "respond"),
    ({MODE: "ask", LEVEL: "autonomous"}, "respond"),
    ({MODE: "plan", LEVEL: "autonomous"}, "propose"),
    ({MODE: "plan"}, "propose"),
    ({LEVEL: "autonomous"}, "auto"),  # Act by default at the autonomous level, as 5.1.3 ran it
    ({LEVEL: "careful"}, "propose"),
    ({MODE: "act", LEVEL: "something else"}, "act"),
    ({MODE: "auto", LEVEL: "standard"}, "act"),  # never written: read as 5.1.3 reads it
])
def test_a_profile_migrates_once_without_writing_anything(fake_qgs_settings, stored, posture):  # noqa: F811
    fake_qgs_settings.update(stored)
    assert agent_settings.read_posture() == posture
    assert fake_qgs_settings == stored  # nothing written: the same pair reads the same mode again
    assert agent_settings.read_posture() == posture


@pytest.mark.parametrize("posture, pair", [("respond", ("ask", "standard")), ("propose", ("plan", "standard")),
                                           ("act", ("act", "standard")), ("auto", ("act", "autonomous"))])
def test_the_mode_picked_is_kept_as_an_older_version_reads_it(fake_qgs_settings, posture, pair):  # noqa: F811
    fake_qgs_settings.update({MODE: "act", LEVEL: "autonomous"})
    agent_settings.write_posture(posture)
    assert (fake_qgs_settings[MODE], fake_qgs_settings[LEVEL]) == pair
    assert agent_settings.read_posture() == posture


def test_auto_left_for_another_mode_does_not_come_back(fake_qgs_settings):  # noqa: F811
    fake_qgs_settings.update({MODE: "act", LEVEL: "autonomous"})
    assert agent_settings.read_posture() == "auto"
    agent_settings.write_posture("respond")
    agent_settings.write_posture("act")
    assert agent_settings.read_posture() == "act"


def test_saving_the_other_settings_leaves_the_mode_alone(fake_qgs_settings):  # noqa: F811
    fake_qgs_settings.update({MODE: "act", LEVEL: "autonomous"})
    values = agent_settings.load_settings()
    assert not hasattr(values, "autonomy")
    agent_settings.save_settings(values)
    assert (fake_qgs_settings[MODE], fake_qgs_settings[LEVEL]) == ("act", "autonomous")
    assert agent_settings.read_posture() == "auto"


def test_the_chat_gives_its_policy_the_sources_its_handlers_accept(monkeypatch):
    import importlib
    sources = importlib.import_module(chat_controller.__name__.replace(".ui.controllers.agent_chat_controller",
                                                                      ".core.agent.sources"))
    ticked = [sources.Source("osm_tiles", "OSM", "xyz", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
              sources.Source("overpass_fr", "Overpass FR", "overpass", "https://overpass.kumi.systems/api"),
              sources.Source("db_parcels_a1b2c3", "Parcels", "database", "Parcels", "local")]
    monkeypatch.setattr(chat_controller, "enabled", lambda all_of_them, ids: ticked)
    monkeypatch.setattr(chat_controller, "build_handlers", lambda *args, **kwargs: {})
    monkeypatch.setattr(chat_controller, "settings_handlers", lambda *args, **kwargs: {})
    monkeypatch.setattr(chat_controller, "_default_export_root", lambda: None)

    class Host(_Host):
        def _accessor(self):
            return SimpleNamespace(configured_domains=lambda: "data.example.org:wfs")

    host = Host()
    host._policy = chat_controller.PermissionPolicy()
    tools_and_handlers = chat_controller.AgentChatController.tools_and_handlers
    tools_and_handlers(host, agent_settings.AgentSettings(preset="anthropic"), for_chat=False)
    assert host._policy.sources is None  # a recipe, another application: none
    tools_and_handlers(host, agent_settings.AgentSettings(preset="anthropic"))
    assert host._policy.sources == {"osm_tiles": "xyz", "overpass_fr": "overpass", "db_parcels_a1b2c3": "database",
                                    "data.example.org": "wfs"}
    # add_layer alone: the hosts of the sources of data only (a basemap or an Overpass server is none)
    assert host._policy.hosts == {("data.example.org", None)}
