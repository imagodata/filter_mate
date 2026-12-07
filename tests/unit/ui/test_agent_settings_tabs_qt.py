# -*- coding: utf-8 -*-
"""The five tabs of the agent settings (5.1.4), on real Qt widgets (PyQt5, offscreen): Provider, Sources with its search,
Permissions with the exceptions by tool folded, Memory & history, Integrations; the two questions (MCP server).

Loaded under a private package with ``qgis.PyQt`` pointing at PyQt5 for the import only (the root conftest mocks Qt
for the other tests), and ``qgis.core`` mocked: no request leaves, the tester is a fake. Skipped without PyQt5.
"""
import importlib
import json
import os
import pathlib
import sys
import types
import xml.etree.ElementTree as ElementTree
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_settings_tabs_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        # imported by the dialog when it is built, after the stubs are gone: load it while they stand
        importlib.import_module(f"{_PKG}.adapters.agent.cloud_account")
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel"),
                importlib.import_module(f"{_PKG}.adapters.agent.settings"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module, settings_module = _load()
AgentSettingsDialog = panel_module.AgentSettingsDialog

TOOLS = [("apply_filter", "Filter a layer", 2), ("export_layers", "Export layers", 4), ("zoom_to", "Zoom to features", 0)]


def _dialog(tools=TOOLS, **kwargs):
    values = kwargs.pop("values", None) or settings_module.AgentSettings()
    dialog = AgentSettingsDialog(values, settings_module.target_of, None, tools=tools, **kwargs)
    dialog._fetch_ollama_models = lambda: None
    return dialog


def test_six_tabs_in_this_order_and_the_names_of_before_lead_to_their_new_tab():
    dialog = _dialog()
    assert [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())] == [
        "Provider", "Cloud account", "Sources", "Permissions", "Memory && history", "Integrations"]
    for old, new in (("autonomy", "permissions"), ("tools", "permissions"), ("other_applications", "integrations")):
        dialog.select_tab(old)
        assert dialog.tabs.currentWidget() is dialog._tab_pages[new]
    assert dialog.tool_rules_toggle.isChecked()  # a link to "tools" lands on the tools, not on a folded section
    dialog.deleteLater()


def test_the_exceptions_by_tool_are_folded_unless_a_rule_is_set_and_filterable():
    dialog = _dialog()
    assert not dialog.tool_rules_toggle.isChecked() and not dialog.tool_rules_body.isVisibleTo(dialog)
    dialog.tool_rules_toggle.click()
    assert dialog.tool_rules_body.isVisibleTo(dialog.tool_rules_toggle.parent())
    dialog.tool_filter.setText("export")
    hidden = [dialog.tool_rules.topLevelItem(row).isHidden() for row in range(dialog.tool_rules.topLevelItemCount())]
    assert sorted(hidden) == [False, True, True]
    dialog.tool_filter.setText("")
    assert not any(dialog.tool_rules.topLevelItem(row).isHidden() for row in range(3))
    dialog.deleteLater()
    opened = _dialog(values=settings_module.AgentSettings(tool_rules='{"zoom_to": "never"}'))
    assert opened.tool_rules_toggle.isChecked()  # a rule that is set is not hidden
    assert opened.chosen_tool_rules() == {"zoom_to": "never"}
    opened.deleteLater()


def test_the_sources_are_searched_by_name_or_note_and_a_group_without_a_match_goes():
    dialog = _dialog()
    dialog.select_tab("sources")
    tree = dialog.sources_tree

    def shown():
        return [(tree.topLevelItem(g).text(0), [tree.topLevelItem(g).child(i).text(0) for i in range(tree.topLevelItem(g).childCount())
                                                  if not tree.topLevelItem(g).child(i).isHidden()])
                for g in range(tree.topLevelItemCount()) if not tree.topLevelItem(g).isHidden()]

    everything = shown()
    dialog.sources_search.setText("data.gouv")
    found = shown()
    assert found and all(items for _group, items in found) and len(found) < len(everything)
    assert any("data.gouv.fr" in item for _group, items in found for item in items)
    dialog.sources_search.setText("zzzz-nothing")
    assert shown() == []
    dialog.sources_search.setText("")
    assert shown() == everything
    checked = dialog.chosen_sources()
    dialog.sources_search.setText("data.gouv")
    assert dialog.chosen_sources() == checked  # a search hides, it never unticks
    dialog.deleteLater()


def test_what_the_menu_held_is_in_the_settings():
    chosen = []
    dialog = _dialog(designer=True, followup="queue", export_folder="/data/exports",
                     folder_chooser=lambda parent: chosen.append(parent) or "/data/other")
    assert dialog.chosen_designer() is True and dialog.chosen_followup() == "queue"
    assert dialog.export_folder_label.full_text() == "/data/exports"
    dialog.export_folder_button.click()
    assert chosen == [dialog] and dialog.export_folder_label.full_text() == "/data/other"
    dialog.designer_workspace.setChecked(False)
    dialog.followup_choice.setCurrentIndex(0)
    assert dialog.chosen_designer() is False and dialog.chosen_followup() == "push"
    dialog.deleteLater()


def test_the_export_folder_stays_when_none_is_chosen():
    dialog = _dialog(export_folder="/data/exports", folder_chooser=lambda parent: None)
    dialog.export_folder_button.click()
    assert dialog.export_folder_label.full_text() == "/data/exports"
    empty = _dialog()
    assert "asked at the first export" in empty.export_folder_label.full_text()
    dialog.deleteLater()
    empty.deleteLater()


def test_the_microphone_is_set_up_from_the_integrations_tab():
    opened = []
    dialog = _dialog(microphone_setup=lambda: opened.append(True))
    assert dialog.microphone_button.isEnabled()
    dialog.microphone_button.click()
    assert opened == [True]
    assert not _dialog().microphone_button.isEnabled()
    dialog.deleteLater()


def test_turning_the_mcp_server_on_asks_what_it_lets_others_do_and_a_refusal_leaves_it_off():
    asked = []
    dialog = _dialog(confirm=lambda title, text: asked.append((title, text)) or False)
    assert not dialog.mcp_enabled.isChecked()
    dialog.mcp_enabled.click()
    assert len(asked) == 1 and asked[0][0] == "MCP server"
    for words in ("other applications", "drive QGIS", "Act mode", "access token"):
        assert words in asked[0][1]
    assert not dialog.mcp_enabled.isChecked() and not dialog.mcp_port.isEnabled()
    assert dialog.chosen_mcp_token() == ""  # the token the click made is not kept, to be saved with the settings
    dialog.deleteLater()


def test_an_agreement_turns_it_on_and_turning_it_off_asks_nothing():
    asked = []
    dialog = _dialog(confirm=lambda title, text: asked.append(title) or True)
    dialog.mcp_enabled.click()
    assert dialog.mcp_enabled.isChecked() and dialog.mcp_port.isEnabled() and asked == ["MCP server"]
    assert dialog.chosen_mcp_token()  # agreed: the server has its token
    dialog.mcp_enabled.click()
    assert not dialog.mcp_enabled.isChecked() and asked == ["MCP server"]
    dialog.deleteLater()


def test_a_server_already_on_in_the_settings_is_not_asked_about_when_the_dialog_opens():
    asked = []
    dialog = _dialog(values=settings_module.AgentSettings(mcp_enabled=True), confirm=lambda *a: asked.append(a) or False)
    assert dialog.mcp_enabled.isChecked() and asked == []
    dialog.deleteLater()


def test_the_accent_color_of_the_conversation_follows_qgis_then_the_system_unless_asked_otherwise():
    dialog = _dialog()
    assert dialog.chosen_accent() == "auto"  # the default
    assert "color of QGIS or of your system" in dialog.accent_note.text()  # none can be read here
    assert dialog.chosen_custom_accent() is None
    dialog.deleteLater()
    dialog = _dialog(accent="auto", auto_accent=("#E3008C", "system"))
    assert dialog.chosen_accent() == "auto" and "#e3008c" in dialog.accent_note.text()
    assert "your system" in dialog.accent_note.text()
    assert dialog.accent_choice.accessibleName() == "Accent color of the conversation"
    dialog.deleteLater()
    dialog = _dialog(auto_accent=("#112233", "qgis"))
    assert "#112233" in dialog.accent_note.text() and "QGIS" in dialog.accent_note.text()
    dialog.accent_choice.setCurrentIndex(dialog.accent_choice.findData("plugin"))
    assert dialog.chosen_accent() == "plugin" and dialog.chosen_custom_accent() is None
    dialog.deleteLater()
    assert _dialog(accent="nonsense").chosen_accent() == "auto"
    assert _dialog(accent="system").chosen_accent() == "auto"  # the name of the former option


def test_the_swatch_of_the_custom_color_shows_in_the_custom_mode_only_and_picks_a_color():
    asked = []
    dialog = _dialog(color_picker=lambda current: asked.append(current) or "#E3008C")
    dialog.show()
    assert not dialog.accent_swatch.isVisible()
    assert dialog.accent_note.isVisible()  # what the automatic mode follows
    dialog.accent_choice.setCurrentIndex(dialog.accent_choice.findData("custom"))
    assert asked and dialog.chosen_accent() == "custom"  # no color yet: the picker opens at once
    assert dialog.chosen_custom_accent() == "#e3008c"
    assert dialog.accent_swatch.isVisible() and not dialog.accent_note.isVisible()
    assert "#e3008c" in dialog.accent_swatch.styleSheet()
    dialog.accent_swatch.click()  # the swatch asks again, from the color in use
    assert asked[-1] == "#e3008c"
    dialog.accent_choice.setCurrentIndex(dialog.accent_choice.findData("plugin"))
    assert not dialog.accent_swatch.isVisible() and dialog.chosen_custom_accent() == "#e3008c"  # kept
    dialog.close()
    dialog.deleteLater()


def test_a_color_stored_for_the_custom_mode_is_shown_and_a_cancelled_picker_changes_nothing():
    dialog = _dialog(accent="custom", custom_accent="#00AA55", color_picker=lambda current: None)
    assert dialog.chosen_accent() == "custom" and dialog.chosen_custom_accent() == "#00aa55"
    dialog.accent_swatch.click()  # cancelled
    assert dialog.chosen_custom_accent() == "#00aa55"
    dialog.deleteLater()
    dialog = _dialog(color_picker=lambda current: None, auto_accent=("#112233", "qgis"))
    dialog.accent_choice.setCurrentIndex(dialog.accent_choice.findData("custom"))  # cancelled at once
    assert dialog.chosen_custom_accent() == "#112233"  # what the swatch shows is what is kept
    dialog.deleteLater()
