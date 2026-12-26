"""Exercise the Haiku profile in real QGIS/Qt, without a network or paid model.

Run with the repository mounted read-only at /src inside a qgis/qgis image.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import types

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
profile_dir = tempfile.mkdtemp(prefix='filtermate-haiku-')
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = profile_dir
os.environ['QGIS_AUTH_DB_DIR_PATH'] = profile_dir
os.environ['FILTERMATE_LOG_DIR'] = profile_dir

from qgis.core import Qgis, QgsApplication  # noqa: E402
from qgis.PyQt.QtCore import QTranslator  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cloud_fixture  # noqa: E402


def main():
    app = QgsApplication([], True)
    app.initQgis()
    translation = QTranslator()
    assert translation.load(str(Path(__file__).resolve().parents[2] / 'i18n' / 'FilterMate_fr.qm'))
    app.installTranslator(translation)
    package = types.ModuleType('filter_mate')
    package.__path__ = [str(Path(__file__).resolve().parents[2])]
    sys.modules['filter_mate'] = package
    from filter_mate.adapters.agent.settings import (AgentSettings, load_settings, provider_config, read_key, save_settings,
                                                     target_of)
    from filter_mate.core.agent import haiku_optimization
    from filter_mate.core.agent.providers import create_provider
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController

    target = target_of('')
    authcfg = cloud_fixture.open_session(target)
    values = AgentSettings(model='claude-haiku-5-5', haiku_optimized=True, consent=True, consent_target=target,
                           authcfg=authcfg, key_target=target)
    save_settings(values)
    assert load_settings().optimized_haiku
    dialog = AgentSettingsDialog(load_settings(), target_of)
    assert dialog.haiku_optimized.isEnabled() and dialog.haiku_optimized.isChecked()
    assert dialog.haiku_optimized.text() == 'Haiku optimisé pour FilterMate'
    dialog.model.setEditText('claude-sonnet-5-5')
    assert not dialog.haiku_optimized.isEnabled()
    dialog.model.setEditText('claude-haiku-5-5')
    assert dialog.haiku_optimized.isEnabled() and dialog.haiku_optimized.isChecked()
    dialog.close()
    print('PASS QGIS settings persistence, Qt model controls and French translation', flush=True)

    instructions = AgentChatController._prompt(values, [])
    assert instructions.startswith(haiku_optimization.SYSTEM_PROMPT)
    assert 'never guess coordinates' in instructions
    assert len(instructions) < len(AgentChatController._prompt(AgentSettings(model=values.model), []))
    provider = create_provider(provider_config(values, read_key(authcfg)))
    body = json.loads(provider.build_request(instructions, [], []).body)
    assert body['max_tokens'] == 4096
    assert body['output_config'] == {'effort': 'low'}
    assert body['model'] == 'claude-haiku-5-5'
    print('PASS controller uses the specialized prompt and optimized API payload', flush=True)

    controller = AgentChatController(lambda _panel: None, types.SimpleNamespace(get_public_api=lambda: None))
    try:
        panel = controller.panel
        assert panel._effort_actions['low'].isChecked()
        panel._effort_actions[''].trigger()
        assert panel._effort_actions[''].isChecked()

        panel._effort_actions['high'].trigger()
        assert panel._effort_actions['high'].isChecked()
        panel.more_button.menu().aboutToShow.emit()
        effort_menu = next(action.menu() for action in panel.models_menu.actions()
                           if action.text() == 'Effort de raisonnement')
        next(action for action in effort_menu.actions() if action.text() == 'Automatique').trigger()
        assert panel._effort_actions[''].isChecked()
        controller._refresh_ready()
        assert panel._effort_actions[''].isChecked()
        provider = create_provider(provider_config(load_settings(), read_key(authcfg)))
        body = json.loads(provider.build_request(instructions, [], []).body)
        assert 'output_config' not in body and body['max_tokens'] == 4096
    finally:
        controller.shutdown()
    print('PASS Automatic effort persists from both the button and the model menu', flush=True)
    print('PASS QGIS ' + Qgis.QGIS_VERSION, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
