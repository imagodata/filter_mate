"""Personal Cloud library in QGIS. Cloud documents enter the project only as reviewed copies."""
from __future__ import annotations

import json
from urllib.parse import urlsplit
from uuid import UUID

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout

from ...adapters.agent.recipes_store import read_recipes, write_recipes
from ...core.agent.cloud_library import copy_name, favorite_content, import_recipe, library_name_key, recipe_content
from ...core.agent.recipes import RecipeError, plain
from ...core.agent.sql_guard import filter_problem


def _tr(text):
    return QCoreApplication.translate('AgentPanel', text)


def _confirm(parent, title, words, content=None):
    dialog = QMessageBox(parent)
    dialog.setWindowTitle(title)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(words)
    if content is not None:
        dialog.setDetailedText(json.dumps(content, ensure_ascii=False, indent=2))
    dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return dialog.exec() == QMessageBox.StandardButton.Yes


class CloudLibraryDialog(QDialog):
    def __init__(self, account_request, origin, favorites, recipes_changed, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr('Personal Cloud library'))
        self.resize(620, 420)
        self._request, self._origin = account_request, origin
        self._favorites, self._recipes_changed = favorites, recipes_changed
        self._project = QgsProject.instance()
        self._project_closed = False

        layout = QVBoxLayout(self)
        self.status = QLabel(self)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.items = QListWidget(self)
        layout.addWidget(self.items, 1)
        self.items.currentItemChanged.connect(self._selection)
        upload = QHBoxLayout()
        self.refresh_button = QPushButton(_tr('Refresh library'), self)
        self.favorite_button = QPushButton(_tr('Send a favorite…'), self)
        self.recipe_button = QPushButton(_tr('Send a recipe…'), self)
        upload.addWidget(self.refresh_button)
        upload.addWidget(self.favorite_button)
        upload.addWidget(self.recipe_button)
        layout.addLayout(upload)
        actions = QHBoxLayout()
        self.copy_button = QPushButton(_tr('Copy a version to this project…'), self)
        self.delete_button = QPushButton(_tr('Delete from Cloud…'), self)
        close = QPushButton(_tr('Close'), self)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        actions.addWidget(close)
        layout.addLayout(actions)
        self.refresh_button.clicked.connect(self.refresh)
        self.favorite_button.clicked.connect(lambda: self._run(lambda: self._send('favorite')))
        self.recipe_button.clicked.connect(lambda: self._run(lambda: self._send('recipe')))
        self.copy_button.clicked.connect(lambda: self._run(self._copy))
        self.delete_button.clicked.connect(lambda: self._run(self._delete))
        close.clicked.connect(self.reject)
        self._project.cleared.connect(self._project_changed)
        self._project.readProject.connect(self._project_changed)
        self._entries, self._limits = [], {}
        self._busy = False
        self._selection()

    def _project_changed(self, *_):
        self.reject()

    def reject(self):
        self._project_closed = True
        super().reject()

    def _selection(self, *_):
        has_selection = self.items.currentItem() is not None
        self.refresh_button.setEnabled(not self._busy)
        self.copy_button.setEnabled(not self._busy and has_selection)
        self.delete_button.setEnabled(not self._busy and has_selection)
        self.favorite_button.setEnabled(not self._busy and self._favorites is not None and bool(self._limits.get('favorite')))
        self.recipe_button.setEnabled(not self._busy and bool(self._limits.get('recipe')))

    def _run(self, action):
        if self._busy:
            return
        self._busy = True
        self._selection()
        try:
            action()
        except RecipeError:
            self.status.setText(_tr('This recipe needs compatible steps and uniquely named layers in the project.'))
        except (ValueError, KeyError, TypeError, RuntimeError) as exc:
            self.status.setText(str(exc) if getattr(exc, 'cloud_public', False)
                                else _tr('The library operation could not be completed. Refresh and try again.'))
        finally:
            self._busy = False
            self._selection()

    def refresh(self):
        self._run(self._load)

    def _load(self):
        value = self._request('/v1/library')
        entries, limits = value['items'], value['limits']
        if not isinstance(entries, list) or not isinstance(limits, dict) or len(entries) > 120:
            raise ValueError()
        self.items.clear()
        self._entries, self._limits = entries, limits
        for row in entries:
            kind = _tr('Favorite') if row['kind'] == 'favorite' else _tr('Recipe')
            item = QListWidgetItem(_tr('{} · {} · v{}').format(kind, plain(row['name'], 60), int(row['version'])))
            item.setData(Qt.ItemDataRole.UserRole, row)
            self.items.addItem(item)
        self._summary()

    def _summary(self):
        self.status.setText(_tr('Favorites: {} / {} · Recipes: {} / {}. Import and deletion remain available after expiry.').format(
            sum(row['kind'] == 'favorite' for row in self._entries), int(self._limits.get('favorite', 0)),
            sum(row['kind'] == 'recipe' for row in self._entries), int(self._limits.get('recipe', 0))))

    def _layer_name(self, reference):
        exact = self._project.mapLayer(reference)
        name = exact.name() if exact is not None else reference
        if len(self._project.mapLayersByName(name)) != 1:
            raise RecipeError('Layer names must match uniquely')
        return name

    def _send(self, kind):
        if kind == 'favorite':
            available = [(fav.name, content) for fav in self._favorites.get_all_favorites()
                         if (content := favorite_content(fav)) is not None]
        else:
            available = [(recipe['name'], recipe) for recipe in read_recipes(self._project)]
        if not available:
            self.status.setText(_tr('This project has no compatible items to send.'))
            return
        labels = ['{}. {}'.format(index, plain(name, 60)) for index, (name, _) in enumerate(available, 1)]
        selected, ok = QInputDialog.getItem(self, self.windowTitle(), _tr('Choose an item'), labels, editable=False)
        if not ok or self._project_closed:
            return
        name, content = available[labels.index(selected)]
        name = name.strip()
        if kind == 'recipe':
            content = recipe_content(content, self._layer_name)
        current = next((row for row in self._entries if row['kind'] == kind
                        and library_name_key(row['name']) == library_name_key(name)), None)
        host = urlsplit(self._origin()).netloc
        words = (_tr('Send “{}” to {} as a new version of the existing item?')
                 if current else _tr('Send “{}” to your private library on {}?')).format(name, host)
        preview = dict(name=name, kind=kind, content=content)
        if _confirm(self, self.windowTitle(), words + '\n' + _tr('Review the exact content under Show Details.'), preview):
            if self._project_closed:
                return
            self._request('/v1/library', dict(preview, previous=current['revision'] if current else None))
            self._load()
            self.status.setText(_tr('Saved to your Cloud library.'))

    def _selected(self):
        return self.items.currentItem().data(Qt.ItemDataRole.UserRole)

    def _copy(self):
        selected = self._selected()
        path = '/v1/library/items/' + UUID(selected['id']).hex
        history = self._request(path)['versions']
        if self._project_closed:
            return
        labels = ['v' + str(int(row['version'])) for row in history]
        version, ok = QInputDialog.getItem(self, self.windowTitle(), _tr('Choose a version'), labels, editable=False)
        if not ok or self._project_closed:
            return
        value = self._request(path + '/' + version[1:])
        if self._project_closed:
            return
        if not _confirm(self, self.windowTitle(), _tr('Copy “{}” to the current project?').format(value['name'])
                        + '\n' + _tr('Review the exact content under Show Details.'), value['content']):
            return
        if self._project_closed:
            return
        if value['kind'] == 'favorite':
            if not self._copy_favorite(value['name'], value['content']):
                return
        elif value['kind'] == 'recipe':
            updated = import_recipe(read_recipes(self._project), value['name'], value['content'], self._layer_name)
            write_recipes(updated, self._project)
            if self._recipes_changed:
                self._recipes_changed()
        else:
            raise ValueError()
        self.status.setText(_tr('Copied to this project.'))

    def _copy_favorite(self, name, content):
        if self._favorites is None or filter_problem(content['expression']):
            raise ValueError()
        layers = [layer for layer in self._project.mapLayers().values() if isinstance(layer, QgsVectorLayer)]
        labels = ['{}. {}'.format(index, layer.name()) for index, layer in enumerate(layers, 1)]
        preferred = next((index for index, layer in enumerate(layers) if layer.name() == content['layer_name']), 0)
        if not labels:
            raise ValueError()
        label, ok = QInputDialog.getItem(self, self.windowTitle(), _tr('Choose the vector layer for this favorite'),
                                         labels, current=preferred, editable=False)
        if not ok or self._project_closed:
            return False
        layer = layers[labels.index(label)]
        if self._project.mapLayer(layer.id()) is None:
            raise ValueError()
        name = copy_name(plain(name, 60), [fav.name for fav in self._favorites.get_all_favorites()])
        saved = self._favorites.add_favorite(name=name, expression=content['expression'], layer_name=layer.name(),
            layer_id=layer.id(), layer_provider=layer.providerType(), description=content['description'], tags=content['tags'])
        if not saved:
            raise ValueError()
        return True

    def _delete(self):
        row = self._selected()
        if _confirm(self, self.windowTitle(), _tr('Delete “{}” and all its Cloud versions?').format(row['name'])):
            self._request('/v1/library/delete', {'kind': row['kind'], 'id': row['id'], 'previous': row['revision']})
            self._load()
            self.status.setText(_tr('Cloud item deleted.'))
