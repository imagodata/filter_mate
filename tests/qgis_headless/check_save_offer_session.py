"""The question of a native Save can be muted for this QGIS process without disabling manual saves.

2026-11-29: the card "Keep this work?" the thread showed after each request is gone; no card is ever put there.
"""
import os
import sys
import types
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('FILTERMATE_LOG_DIR', '/tmp/fm-save-offer-session-logs')
from qgis.core import QgsApplication, Qgis
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QMessageBox, QFileDialog

app = QgsApplication([], False)
app.initQgis()
package = types.ModuleType('filter_mate')
package.__path__ = [os.environ.get('FM_REPO', '/src')]
sys.modules['filter_mate'] = package
from filter_mate.ui.widgets.agent_panel import AgentPanel
from filter_mate.ui.widgets.agent_thread import ConfirmCard
from filter_mate.ui.controllers import agent_data

panel = AgentPanel()
panel.resize(600, 700)
panel.show()
host = types.SimpleNamespace(panel=panel, chat_busy=lambda: False)
ui = agent_data.AgentDataController(host)
assert not agent_data.save_offers_suppressed()


def decline():
    box = app.activeModalWidget()
    assert isinstance(box, QMessageBox)
    box.checkBox().setChecked(True)
    box.button(QMessageBox.StandardButton.No).click()


QTimer.singleShot(0, decline)
assert ui._ask_to_save('/chosen/project.qgz') == QMessageBox.StandardButton.No
assert agent_data.save_offers_suppressed()
ui.close()
ui = agent_data.AgentDataController(host)
assert not hasattr(ui, 'offer')
with patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')) as choose, patch.object(
        agent_data.data_store, 'pending_layers', return_value=[]):
    assert ui.save() is False
    assert choose.call_count == 1
print('PASS native checkbox, dock recreation and explicit manual save', flush=True)

app.setProperty(agent_data._SUPPRESS_SAVE_OFFERS, False)
texts = []


def read_and_decline():
    box = app.activeModalWidget()
    texts.append(box.text())
    box.button(QMessageBox.StandardButton.No).click()


QTimer.singleShot(0, read_and_decline)
assert ui._ask_to_save('/chosen/project.qgz') == QMessageBox.StandardButton.No
assert 'temporary folder of QGIS' in texts[0] and 'memory' not in texts[0], texts
assert not panel.findChildren(ConfirmCard)
print(f'PASS QGIS {Qgis.QGIS_VERSION}: the native Save question names the temporary folder; no card', flush=True)
os._exit(0)
