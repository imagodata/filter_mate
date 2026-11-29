from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_agent_chat_lifecycle import _load, _module, ctrl_module

pytestmark = pytest.mark.unit


@pytest.fixture
def data_ui(ctrl_module, monkeypatch):
    import sys
    properties = {}
    application = SimpleNamespace(property=properties.get, setProperty=lambda key, value: properties.update({key: value}))
    monkeypatch.setattr(sys.modules['qgis.core'], 'QgsApplication', SimpleNamespace(instance=lambda: application), raising=False)
    store = _module(monkeypatch, ".adapters.agent.data_store", pending_layers=lambda project: [])
    _module(monkeypatch, ".adapters.agent.save_location",
            suggested_project_path=MagicMock(return_value="/chosen/Rivers.qgz"), remember_project_folder=MagicMock())
    module = _load(monkeypatch, "ui.controllers.agent_data", "ui/controllers/agent_data.py")
    host = SimpleNamespace(panel=MagicMock(), chat_busy=lambda: False)
    ui = module.AgentDataController(host)
    return module, ui, host, store


def test_no_card_is_put_in_the_thread_after_a_request(data_ui):
    """2026-11-29: the data of the agent are files in the temporary folder of QGIS; the card "Keep this work?" is gone.
    The agent menu still saves them, and a native QGIS Save still asks."""
    _, ui, host, store = data_ui
    store.pending_layers = lambda project: [SimpleNamespace(id=lambda: "l1", source=lambda: "/tmp/a.gpkg", name=lambda: "R")]
    assert not hasattr(ui, "offer")
    host.panel.add_confirm_card.assert_not_called()


def test_cancelled_destination_keeps_everything_in_the_temporary_folder(data_ui, monkeypatch):
    module, ui, host, store = data_ui
    ui.project.fileName = lambda: "/chosen/map.qgz"
    import sys
    widgets = sys.modules["qgis.PyQt.QtWidgets"]
    dialog = SimpleNamespace(getSaveFileName=MagicMock(return_value=("", "")))
    monkeypatch.setattr(widgets, "QFileDialog", dialog)
    assert ui.save() is False
    dialog.getSaveFileName.assert_called_once()
    assert dialog.getSaveFileName.call_args.args[2] == "/chosen/Rivers.qgz"
    store.persist.assert_not_called()
    module.remember_project_folder.assert_not_called()


@pytest.mark.parametrize("failure", [False, True])
def test_only_a_successful_save_remembers_the_shared_folder(data_ui, monkeypatch, failure):
    import sys
    module, ui, host, store = data_ui
    dialog = SimpleNamespace(getSaveFileName=MagicMock(return_value=("/chosen/Analysis", "")))
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtWidgets"], "QFileDialog", dialog)
    store.persist.return_value = "/chosen"
    if failure:
        store.persist.side_effect = OSError("disk full")
    assert ui.save() is not failure
    store.persist.assert_called_once_with(ui.project, "/chosen/Analysis.qgz")
    if failure:
        module.remember_project_folder.assert_not_called()
    else:
        module.remember_project_folder.assert_called_once_with("/chosen/Analysis.qgz")


def test_saving_while_a_tool_runs_does_not_open_a_dialog_or_change_providers(data_ui):
    _, ui, host, store = data_ui
    host.chat_busy = lambda: True
    assert ui.save() is False
    store.persist.assert_not_called()
    host.panel.set_status.assert_called_once()


def test_saving_waits_for_a_filter_job_or_external_tool(data_ui):
    _, ui, host, store = data_ui
    host._checkpoint = SimpleNamespace(busy=lambda: 'a filter is running')
    assert ui.save() is False
    host._checkpoint = SimpleNamespace(busy=lambda: '')
    host._mcp = SimpleNamespace(busy=True)
    assert ui.save() is False
    store.persist.assert_not_called()


def test_unloading_the_panel_leaves_project_data_alive(data_ui):
    _, ui, _, store = data_ui
    ui.close()
    store.close.assert_not_called()
    assert not ui._connections


def test_suppressing_save_questions_survives_dock_recreation_and_project_changes(data_ui, monkeypatch):
    module, ui, host, store = data_ui
    store.pending_layers = lambda project: [object()]
    module.suppress_save_offers()  # "Do not offer again this session", ticked in the question of a native Save
    ui.close()
    other = module.AgentDataController(host)
    other._reset()
    other.project.fileName = lambda: '/chosen/project.qgz'
    question = MagicMock()
    monkeypatch.setattr(other, '_ask_to_save', question)
    other._before_write(object())
    question.assert_not_called()
    store.persist.assert_not_called()


def test_suppression_does_not_disable_manual_save_or_persist_to_next_qgis_session(data_ui, monkeypatch):
    import sys
    module, ui, host, store = data_ui
    module.suppress_save_offers()
    choose = MagicMock(return_value=('', ''))
    monkeypatch.setattr(sys.modules['qgis.PyQt.QtWidgets'], 'QFileDialog', SimpleNamespace(getSaveFileName=choose))
    assert ui.save() is False
    choose.assert_called_once()
    replacement = SimpleNamespace(property=lambda name: None)
    monkeypatch.setattr(sys.modules['qgis.core'], 'QgsApplication', SimpleNamespace(instance=lambda: replacement))
    assert not module.save_offers_suppressed()


def test_suppression_skips_native_save_questions_but_keeps_transient_data_marked_unsaved(data_ui, monkeypatch):
    module, ui, host, store = data_ui
    store.pending_layers = lambda project: [object()]
    ui.project.fileName = lambda: '/chosen/project.qgz'
    module.suppress_save_offers()
    question = MagicMock()
    monkeypatch.setattr(ui, '_ask_to_save', question)
    ui._before_write(object())
    question.assert_not_called()
    assert ui._unsaved
    store.persist.assert_not_called()


def test_suppressing_project_save_suggestions_does_not_suppress_layer_edit_confirmations(data_ui, monkeypatch):
    module, ui, host, store = data_ui
    factory = MagicMock()
    _module(monkeypatch, '.ui.controllers.agent_edit_commits', LayerEditCommits=factory)
    module.suppress_save_offers()
    ui.offer_edits((('roads', 2),))
    factory.return_value.offer.assert_called_once_with((('roads', 2),))
    ui._reset()
    factory.return_value.close.assert_called_once()
