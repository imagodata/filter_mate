# -*- coding: utf-8 -*-
"""
/***************************************************************************
 FilterMate
                                 A QGIS plugin
 FilterMate is a Qgis plugin, an everyday companion that allows you to easily filter your vector layers
                             -------------------
        begin                : 2023-10-26
        git sha              : $Format:%H$
        copyright            : (C) 2023 by imagodata
        email                : imagodata+filter_mate@skiff.com
 ***************************************************************************/

/***************************************************************************
 *                                                                         *
 *   This program is free software; you can redistribute it and/or modify  *
 *   it under the terms of the GNU General Public License as published by  *
 *   the Free Software Foundation; either version 2 of the License, or     *
 *   (at your option) any later version.                                   *
 *                                                                         *
 ***************************************************************************/
"""

from qgis.PyQt.QtCore import QSettings, QTranslator, QCoreApplication, QSize, Qt, QUrl
from qgis.PyQt.QtGui import QIcon, QDesktopServices, QPixmap
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # QGIS < 3.34.2 (Qt5): QAction is in QtWidgets
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (QMessageBox, QCheckBox, QDialog,
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton)
import weakref

import os
import os.path
from math import isfinite
from .filter_mate_app import FilterMateApp
from .config.config import reload_config, get_config_json_path, get_profile_config_json_path
from .infrastructure.logging import get_logger
from .infrastructure import feedback_forms

logger = get_logger(__name__)

# SQLite database of the layer properties, filter history and favorites
# (FilterMateApp.db_name), in the FilterMate folder of the QGIS profile.
LAYER_DATABASE_NAME = 'filterMate_db.sqlite'
# Persistent FID cache of FilterMate 4.x (removed in 5.0, never filled): deleted by a configuration reset
LEGACY_CACHE_DB_NAME = 'filtermate_cache.db'


def _clear_layer_database(db_path):
    """Delete the layer properties and filter history stored in ``db_path``.

    The favorites (fm_favorites) and the project identities they belong to
    (fm_projects) live in the same database and stay.
    """
    import sqlite3
    conn = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table in ('fm_project_layers_properties', 'fm_subset_history'):
            if table in tables:
                conn.execute(f"DELETE FROM {table}")  # nosec B608 - fixed table names
        conn.commit()
    finally:
        conn.close()


def _forget_module_aliases(package, tracked=None):
    """Drop the ``sys.modules`` entries of ``package`` that QGIS would leave behind on unload.

    QGIS tracks what a plugin imports by the ``__name__`` of each module and
    removes those names after ``unload()`` (``qgis.utils._unloadPluginModules``).
    Left behind were:

    - an alias, a name that holds a module of another name (until 5.1.5 the
      compatibility shims of the modules moved to ``filtermate_core`` made
      ``filter_mate.core.domain.x`` the module
      ``filter_mate.filtermate_core.domain.x``), always dropped here;
    - the packages imported only as parents of a module, and the modules
      loaded through ``importlib``, which QGIS never tracked: dropped when
      ``tracked`` (the names QGIS tracked for this plugin) is given.

    After an update or a reload in the session, those names still gave the
    previous code next to the fresh one (two copies of each class,
    ``isinstance`` and ``except`` failing across them). A module QGIS tracked is
    left to QGIS, and so is a Qt resource module (``qCleanupResources``), which
    QGIS cleans up only while it is still in ``sys.modules``.

    Returns:
        The names removed.
    """
    import sys
    prefix = package + '.'
    removed = []
    for key, module in list(sys.modules.items()):
        if not key.startswith(prefix) or module is None:
            continue
        alias = getattr(module, '__name__', key) != key
        untracked = (tracked is not None and key not in tracked
                     and not hasattr(module, 'qCleanupResources'))
        if alias or untracked:
            sys.modules.pop(key, None)
            removed.append(key)
    return removed


def _qgis_tracked_modules(package):
    """The module names QGIS tracked for ``package`` (``qgis.utils._plugin_modules``), None when unknown."""
    try:
        import qgis.utils
        tracked = getattr(qgis.utils, '_plugin_modules', {}).get(package)
    except Exception:  # a private name of QGIS: never fail an unload on it
        return None
    return set(tracked) if tracked else None


class FilterMate:
    """QGIS Plugin Implementation."""

    def __init__(self, iface):
        """Constructor.

        :param iface: An interface instance that will be passed to this class
            which provides the hook by which you can manipulate the QGIS
            application at run time.
        :type iface: QgsInterface
        """

        # Save reference to the QGIS interface
        self.iface = iface
        self.current_index = 0
        # initialize plugin directory
        self.plugin_dir = os.path.dirname(__file__)
        # A profile that never had FilterMate: told here, before anything writes its configuration (initGui does)
        self._note_first_install()

        # initialize locale
        # Try to load config to check for forced language setting
        config_language = None
        try:
            import json
            # The active config (QGIS profile), where the Configuration tab saves the language:
            # the copy in the plugin folder never held it, so a forced language was lost on restart.
            config_path = get_config_json_path()
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
                    # Support both old format (APP.DOCKWIDGET.LANGUAGE) and new format (app.ui.language)
                    config_language = (
                        config_data.get('app', {}).get('ui', {}).get('language', {}).get('value') or
                        config_data.get('APP', {}).get('DOCKWIDGET', {}).get('LANGUAGE', {}).get('value') or
                        'auto'
                    )
        except Exception as e:
            logger.warning(f"Could not load language from config: {e}")

        # Determine locale: use config if not 'auto', otherwise use QGIS setting
        if config_language and config_language != 'auto':
            locale = config_language
        else:
            # Get QGIS locale setting
            locale_setting = QSettings().value('locale/userLocale')
            if locale_setting:
                # Handle both 'fr' and 'fr_FR' formats
                locale = locale_setting.split('_')[0] if '_' in locale_setting else locale_setting[0:2]
            else:
                locale = 'en'

        logger.debug(f"Language detection: config_language={config_language}, locale_setting={QSettings().value('locale/userLocale')}, final locale={locale}")

        locale_path = os.path.join(
            self.plugin_dir,
            'i18n',
            'FilterMate_{}.qm'.format(locale))

        if os.path.exists(locale_path):
            self.translator = QTranslator()
            self.translator.load(locale_path)
            QCoreApplication.installTranslator(self.translator)
            self._current_locale = locale
            feedback_forms.set_locale(locale)
            logger.info(f"Loaded translation: {locale}")
        else:
            self._current_locale = None
            logger.warning(f"Translation file not found: {locale_path}")

        # Declare instance attributes
        self.actions = []
        self.menu = self.tr(u'&FilterMate')
        # Note: Menu name is hardcoded. Custom menu names may be added in future.

        # No iface under qgis_process (Processing only, see initProcessing).
        self.toolbar = self.iface.addToolBar(u'FilterMate') if self.iface is not None else None
        if self.toolbar is not None:
            self.toolbar.setObjectName(u'FilterMate')

        # print "** INITIALIZING FilterMate"

        # v4.4: Initialize QGIS factory BEFORE creating app (required by hexagonal architecture)
        # This must happen in __init__ so AppInitializer can use it
        logger.debug("FilterMate.__init__: Initializing QGIS factory")
        try:
            from .filtermate_core.ports.qgis_port import set_qgis_factory
            from .adapters.qgis.factory import QGISFactory

            factory = QGISFactory()
            set_qgis_factory(factory)
            logger.debug("FilterMate: QGIS factory initialized in __init__")
        except Exception as factory_error:
            logger.error(f"FilterMate: CRITICAL - Could not initialize QGIS factory: {factory_error}")
            # This is critical - without factory, hexagonal services won't work

        # A1 (audit 2026-04-29): Wire the IFeedback adapter so domain code
        # (core/filter/result_processor.py) can push messages without
        # importing iface directly. Failures here downgrade to logger-only
        # output — never block the plugin from loading.
        try:
            from .filtermate_core.ports.qgis_port import set_feedback_adapter
            from .adapters.qgis.qgis_feedback_adapter import QgisMessageBarFeedback

            set_feedback_adapter(QgisMessageBarFeedback())
            logger.debug("FilterMate: Feedback adapter initialized in __init__")
        except Exception as feedback_error:
            logger.error(f"FilterMate: Could not initialize feedback adapter: {feedback_error}")

        self.pluginIsActive = False
        self.app = None
        self._auto_activation_signals_connected = False
        self._project_read_connection = None
        self._new_project_connection = None
        self.processing_provider = None

    # noinspection PyMethodMayBeStatic

    def tr(self, message):
        """Get the translation for a string using Qt translation API.

        We implement this ourselves since we do not inherit QObject.

        :param message: String for translation.
        :type message: str, QString

        :returns: Translated version of message.
        :rtype: QString
        """
        # noinspection PyTypeChecker,PyArgumentList,PyCallByClass
        return QCoreApplication.translate('FilterMate', message)

    def reload_translator(self, locale: str):
        """Reload the translator for a new locale without restarting the plugin.

        Args:
            locale: Language code (e.g. 'fr', 'en', 'de') or 'auto' to use QGIS locale.
        """
        logger.info(f"reload_translator called with locale={locale}")

        if locale == 'auto':
            locale_setting = QSettings().value('locale/userLocale')
            if locale_setting:
                locale = locale_setting.split('_')[0] if '_' in locale_setting else locale_setting[0:2]
            else:
                locale = 'en'
            logger.info(f"reload_translator: auto resolved to {locale}")

        locale_path = os.path.join(self.plugin_dir, 'i18n', f'FilterMate_{locale}.qm')

        # Remove old translator if present
        if hasattr(self, 'translator') and self.translator:
            QCoreApplication.removeTranslator(self.translator)
            logger.info("reload_translator: removed old translator")
        else:
            logger.warning("reload_translator: no existing translator to remove")

        if os.path.exists(locale_path):
            self.translator = QTranslator()
            loaded = self.translator.load(locale_path)
            if loaded:
                QCoreApplication.installTranslator(self.translator)
                self._current_locale = locale
                feedback_forms.set_locale(locale)
                test = self.tr('Open FilterMate panel')
                logger.info(f"Reloaded translation: {locale} (test: '{test}')")
            else:
                logger.error(f"reload_translator: QTranslator.load() returned False for {locale_path}")
        else:
            logger.error(f"Translation file not found: {locale_path}")

    def _add_menu_actions(self):
        """The entries of Vector > FilterMate, the first one in the toolbar too."""
        icon_path = os.path.join(self.plugin_dir, 'icon.png')

        # Main action to open FilterMate
        self._open_action = self.add_action(
            icon_path,
            text=self.tr(u'FilterMate'),
            callback=self.run,
            parent=self.iface.mainWindow(),
            status_tip=self.tr(u'Open FilterMate panel'))

        # The setup, asked with cards in the AGENT panel (no model): its welcome has the link as well
        self._setup_action = self.add_action(
            icon_path,
            text=self.tr(u'Set up FilterMate'),
            callback=self.setup_with_agent,
            parent=self.iface.mainWindow(),
            add_to_toolbar=False,
            status_tip=self.tr(u'A few choices, then every setting before and after: no AI model needed'))

        # What each section does, the sections as panels of QGIS, the buttons: told in the AGENT panel (no model)
        self._tour_action = self.add_action(
            icon_path,
            text=self.tr(u'How FilterMate works'),
            callback=self.show_how_it_works,
            parent=self.iface.mainWindow(),
            add_to_toolbar=False,
            status_tip=self.tr(u'What each section does, the sections as panels of QGIS, where the buttons are'))

        # Action to reset configuration and database
        reset_icon_path = os.path.join(self.plugin_dir, 'icons', 'parameters.png')
        self._reset_action = self.add_action(
            reset_icon_path,
            text=self.tr(u'Reset configuration and database'),
            callback=self.reset_configuration,
            parent=self.iface.mainWindow(),
            add_to_toolbar=False,
            status_tip=self.tr(u'Reset the default configuration and delete the SQLite database'))

        # The forms of the feedback page of the site: the plugin only opens the page (no data sent)
        self._feedback_actions = {}
        for form, text in self._feedback_entries():
            self._feedback_actions[form] = self.add_action(
                icon_path,
                text=text,
                callback=lambda checked=False, f=form: feedback_forms.open_form(f, 'plugin-menu'),
                parent=self.iface.mainWindow(),
                add_to_toolbar=False)

    def _feedback_entries(self):
        """(form, menu text) of the feedback entries of Vector > FilterMate."""
        return (
            ('usage', self.tr(u'Give your opinion')),
            ('feature', self.tr(u'Suggest a feature')),
            ('testers', self.tr(u'Test the experimental features')),
            ('services', self.tr(u'Training and services')),
        )

    def retranslate_actions(self):
        """Retranslate menu and toolbar action texts after a language change.

        Each entry is found by its own reference, never by its place in ``self.actions``: an entry added between
        two others (the setup) took the words of the one after it.
        """
        self.menu = self.tr(u'&FilterMate')
        entries = (
            ('_open_action', self.tr(u'FilterMate'), self.tr(u'Open FilterMate panel')),
            ('_setup_action', self.tr(u'Set up FilterMate'),
             self.tr(u'A few choices, then every setting before and after: no AI model needed')),
            ('_tour_action', self.tr(u'How FilterMate works'),
             self.tr(u'What each section does, the sections as panels of QGIS, where the buttons are')),
            ('_reset_action', self.tr(u'Reset configuration and database'),
             self.tr(u'Reset the default configuration and delete the SQLite database')),
        )
        for name, text, status_tip in entries:
            action = getattr(self, name, None)
            if action is not None:
                action.setText(text)
                action.setStatusTip(status_tip)
        feedback_actions = getattr(self, '_feedback_actions', None)
        if feedback_actions:
            for form, text in self._feedback_entries():
                action = feedback_actions.get(form)
                if action is not None:
                    action.setText(text)

    def add_action(
        self,
        icon_path,
        text,
        callback,
        enabled_flag=True,
        add_to_menu=True,
        add_to_toolbar=True,
        status_tip=None,
        whats_this=None,
        parent=None):
        """Add a toolbar icon to the toolbar.

        :param icon_path: Path to the icon for this action. Can be a resource
            path (e.g. ':/plugins/foo/bar.png') or a normal file system path.
        :type icon_path: str

        :param text: Text that should be shown in menu items for this action.
        :type text: str

        :param callback: Function to be called when the action is triggered.
        :type callback: function

        :param enabled_flag: A flag indicating if the action should be enabled
            by default. Defaults to True.
        :type enabled_flag: bool

        :param add_to_menu: Flag indicating whether the action should also
            be added to the menu. Defaults to True.
        :type add_to_menu: bool

        :param add_to_toolbar: Flag indicating whether the action should also
            be added to the toolbar. Defaults to True.
        :type add_to_toolbar: bool

        :param status_tip: Optional text to show in a popup when mouse pointer
            hovers over the action.
        :type status_tip: str

        :param parent: Parent widget for the new action. Defaults None.
        :type parent: QWidget

        :param whats_this: Optional text to show in the status bar when the
            mouse pointer hovers over the action.

        :returns: The action that was created. Note that the action is also
            added to self.actions list.
        :rtype: QAction
        """

        icon = QIcon(icon_path)
        action = QAction(icon, text, parent)
        action.triggered.connect(callback)
        action.setEnabled(enabled_flag)

        if status_tip is not None:
            action.setStatusTip(status_tip)

        if whats_this is not None:
            action.setWhatsThis(whats_this)

        if add_to_toolbar:
            self.toolbar.addAction(action)

        if add_to_menu:
            self.iface.addPluginToVectorMenu(
                self.menu,
                action)
            # retranslate_actions renames self.menu: unload removes the entries
            # from the submenu they were added to.
            self._vector_menu_name = self.menu

        self.actions.append(action)

        return action

    def initGui(self):
        """Create the menu entries and toolbar icons inside the QGIS GUI."""

        try:
            from .infrastructure.utils import stall_watch
            stall_watch.start()  # its thread now, at a quiet moment: never when a layer task starts
        except Exception as exc:  # a diagnostic: never in the way of the plugin
            logger.debug(f"Stall watch not started: {exc}")

        try:
            # v4.4: QGIS factory already initialized in __init__ (required by AppInitializer)
            # This section kept for backward compatibility verification only
            logger.debug("FilterMate.initGui: Verifying QGIS factory initialization")
            try:
                from .filtermate_core.ports.qgis_port import get_qgis_factory
                factory = get_qgis_factory()
                logger.info("FilterMate: QGIS factory verified in initGui")
            except Exception as verify_error:
                logger.warning(f"FilterMate: QGIS factory not initialized: {verify_error}")
                # Try to initialize as fallback
                try:
                    from .filtermate_core.ports.qgis_port import set_qgis_factory
                    from .adapters.qgis.factory import QGISFactory
                    factory = QGISFactory()
                    set_qgis_factory(factory)
                    logger.debug("FilterMate: QGIS factory initialized as fallback in initGui")
                except Exception as fallback_error:
                    logger.error(f"FilterMate: Could not initialize QGIS factory: {fallback_error}")

            # Install message log filter to suppress known QGIS warnings about missing form dependencies
            logger.debug("FilterMate.initGui: Starting _install_message_filter")
            self._install_message_filter()

            # Force reload configuration from disk to get latest user changes
            logger.debug("FilterMate.initGui: Starting reload_config")
            reload_config()

            # Auto-migrate configuration if needed
            logger.debug("FilterMate.initGui: Starting _auto_migrate_config")
            self._auto_migrate_config()

            # Check and warn about invalid geometry filtering settings
            logger.debug("FilterMate.initGui: Starting _check_geometry_validation_settings")
            self._check_geometry_validation_settings()

            logger.debug("FilterMate.initGui: Creating actions")
            self._add_menu_actions()

            # Connect signals to handle project changes and automatically reload layers
            # Note: layersAdded signal is NOT connected to avoid freeze issues
            logger.debug("FilterMate.initGui: Connecting auto-activation signals")
            self._connect_auto_activation_signals()
            try:
                from qgis.core import QgsProject
                from .adapters.qgis.selection_colour import SelectionColour
                # A project that names no selection colour is read with a white one: a selection nobody sees
                self._selection_colour = SelectionColour(QgsProject.instance(), self.iface.mapCanvas())
            except Exception as exc:  # nothing may stop the plugin from starting
                logger.warning(f"The selection colour of the projects is not watched: {exc}")

            # v5.0: Discover and initialize extensions (QFieldCloud, etc.)
            logger.debug("FilterMate.initGui: Initializing extension system")
            self._init_extensions()

            # Register FilterMate algorithms in the Processing Toolbox
            logger.debug("FilterMate.initGui: Registering Processing provider")
            self.initProcessing()

            # FilterMate 5: remove the derived-file folders of crashed QGIS
            # sessions (live sessions hold a lock), off the startup path. A timer
            # of the plugin, stopped in unload: a QTimer.singleShot still fired
            # after an unload and imported the removed package again.
            from qgis.PyQt.QtCore import QTimer
            self._stale_cache_timer = QTimer()
            self._stale_cache_timer.setSingleShot(True)
            self._stale_cache_timer.timeout.connect(self._cleanup_stale_cache)
            self._stale_cache_timer.start(30000)

            from .adapters.qgis import python_dependencies
            python_dependencies.activate_installed()

            # 2026-11-22: local copies of web service layers (dock button, menu of the layers, project hooks).
            try:
                from .ui.controllers.stream_copy_actions import StreamCopyActions
                self._stream_copy = StreamCopyActions(self.iface)
                self._stream_copy.start()
            except Exception as exc:  # a feature: never in the way of the plugin
                self._stream_copy = None
                logger.warning(f"FilterMate: local copies of web services not available: {exc}")

            canvas = self.iface.mapCanvas()
            menu_signal = getattr(canvas, 'contextMenuAboutToShow', None)
            if menu_signal is not None:
                menu_signal.connect(self._agent_map_menu)
            try:
                from .ui.controllers.agent_processing import ProcessingLayerAction
                self._processing_layer_action = ProcessingLayerAction(self.iface, self._chat_of_agent)
                self._processing_layer_action.start()
            except Exception:
                logger.debug("Could not register the Processing layer action", exc_info=True)

            logger.debug("FilterMate.initGui: Completed successfully")

        except Exception as e:
            import traceback
            error_msg = f"Error in initGui: {str(e)}"
            traceback_msg = traceback.format_exc()
            logger.error(error_msg)
            logger.error(f"Traceback: {traceback_msg}")
            self.iface.messageBar().pushCritical(
                "FilterMate",
                self.tr("Initialization error: {0}").format(str(e))
            )
            # Re-raise to prevent partial initialization
            raise

    @staticmethod
    def _cleanup_stale_cache():
        try:
            import threading
            from .adapters.qgis.coverage_layers import cache as _coverage_cache
            # The root is read here (config, QGIS API); the removal of possibly
            # large folders runs off the main thread.
            threading.Thread(target=_coverage_cache.cleanup_stale_sessions,
                             kwargs={'root': _coverage_cache.cache_root()},
                             name='FilterMate cache cleanup', daemon=True).start()
        except Exception as e:
            logger.debug(f"FilterMate: stale cache sessions not cleaned: {e}")

    # --------------------------------------------------------------------------

    def onClosePlugin(self):
        """Cleanup necessary items here when plugin dockwidget is closed"""

        # print "** CLOSING FilterMate"

        # disconnects
        if self.app and self.app.dockwidget:
            self.app.dockwidget.closingPlugin.disconnect(self.onClosePlugin)

        # remove this statement if dockwidget is to remain
        # for reuse if plugin is reopened
        # Commented next statement since it causes QGIS crashe
        # when closing the docked window:
        # self.dockwidget = None
        # self.app = None

        self.pluginIsActive = False

    def resources_path(self, *args):
            """Get the path to our resources folder.

            :param args List of path elements e.g. ['img', 'logos', 'image.png']
            :type args: str

            :return: Absolute path to the resources folder.
            :rtype: str
            """
            path = str(self.plugin_dir) + os.sep + 'images'

            for item in args:
                path = path + os.sep + item

            return path

    def _confirm_config_reset(self, reason: str, version: str) -> bool:
        """
        Ask user for confirmation before resetting configuration.

        Args:
            reason: Reason for reset ('obsolete', 'corrupted')
            version: Detected version (may be None)

        Returns:
            True if user confirms reset, False otherwise
        """
        if reason == "obsolete":
            title = self.tr("Obsolete configuration detected")
            version_str = f"v{version}" if version else self.tr("unknown version")
            message = self.tr(
                "An obsolete configuration ({}) has been detected.\n\n"
                "Do you want to reset to default settings?\n\n"
                "• Yes: Reset (a backup will be created)\n"
                "• No: Keep current configuration (may cause issues)"
            ).format(version_str)
        elif reason == "corrupted":
            title = self.tr("Corrupted configuration detected")
            message = self.tr(
                "The configuration file is corrupted and cannot be read.\n\n"
                "Do you want to reset to default settings?\n\n"
                "• Yes: Reset (a backup will be created if possible)\n"
                "• No: Cancel (the plugin may not work correctly)"
            )
        else:
            title = self.tr("Configuration reset")
            message = self.tr(
                "The configuration needs to be reset.\n\n"
                "Do you want to continue?"
            )

        reply = QMessageBox.question(
            self.iface.mainWindow(),
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )

        return reply == QMessageBox.StandardButton.Yes

    def _auto_migrate_config(self):
        """Auto-migrate configuration to latest version if needed.

        If an obsolete or corrupted configuration is detected, asks the user
        for confirmation before resetting to default values.
        """
        try:
            from .infrastructure.config.config_migration import ConfigMigration

            migrator = ConfigMigration()

            # Pass the confirmation callback for reset operations
            result = migrator.auto_migrate_if_needed(
                confirm_reset_callback=self._confirm_config_reset
            )

            # Defensive: ensure result is a tuple with 2 elements
            if result is None:
                logger.warning("auto_migrate_if_needed returned None, using defaults")
                performed, warnings = False, []
            elif not isinstance(result, tuple) or len(result) != 2:
                logger.warning(f"auto_migrate_if_needed returned unexpected result: {result}")
                performed, warnings = False, []
            else:
                performed, warnings = result

            # Ensure warnings is a list (defensive programming)
            if warnings is None:
                warnings = []

            # Check if user declined reset
            if any("user declined" in str(w).lower() for w in warnings):
                logger.info("User declined configuration reset")
                self.iface.messageBar().pushWarning(
                    "FilterMate",
                    self.tr("Configuration not reset. Some features may not work correctly.")
                )
                return

            if performed:
                logger.info("Configuration migrated to latest version")

                # Determine the type of action performed
                if any("missing" in str(w).lower() for w in warnings):
                    msg = self.tr("Configuration created with default values")
                    msg_type = "info"
                elif any("corrupted" in str(w).lower() or "failed to load" in str(w).lower() for w in warnings):
                    msg = self.tr("Corrupted configuration reset. Default settings have been restored.")
                    msg_type = "warning"
                elif any("obsolete" in str(w).lower() for w in warnings):
                    msg = self.tr("Obsolete configuration reset. Default settings have been restored.")
                    msg_type = "warning"
                elif any(w.startswith("config_updated:") for w in warnings):
                    # v2.7.6: New settings sections were added
                    added_sections = []
                    for w in warnings:
                        if w.startswith("config_updated:"):
                            added_sections = w.replace("config_updated:", "").split(",")
                            break

                    # Build user-friendly message
                    section_names = {
                        "GEOMETRY_SIMPLIFICATION": self.tr("Geometry Simplification"),
                        "OPTIMIZATION_THRESHOLDS": self.tr("Optimization Thresholds")
                    }
                    friendly_names = [section_names.get(s, s) for s in added_sections]
                    sections_str = ", ".join(friendly_names)

                    msg = self.tr("Configuration updated: new settings available ({sections}). Access via Options menu.").format(sections=sections_str)
                    msg_type = "info"
                else:
                    msg = self.tr("Configuration updated to latest version")
                    msg_type = "success"

                # Display appropriate message
                if msg_type == "success":
                    self.iface.messageBar().pushSuccess("FilterMate", msg)
                elif msg_type == "warning":
                    self.iface.messageBar().pushWarning("FilterMate", msg)
                else:
                    self.iface.messageBar().pushInfo("FilterMate", msg)

            if warnings:
                for warning in warnings:
                    logger.warning(f"Config migration: {warning}")

        except Exception as e:
            import traceback
            logger.error(f"Error during config migration: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")
            self.iface.messageBar().pushCritical(
                "FilterMate",
                self.tr("Error during configuration migration: {}").format(str(e))
            )
            # Don't block plugin initialization if migration fails

    def _install_message_filter(self):
        """Check for layers with missing ValueRelation dependencies and optionally clear warnings.

        QGIS emits individual warnings for each missing layer form dependency.
        This method detects affected layers, clears the message bar after a delay,
        and shows a single consolidated informational message instead.

        The check is triggered:
        1. At plugin initialization (for already loaded projects)
        2. When a project is read/loaded (via readProject signal)
        """
        self._form_dependency_warning_shown = False
        self._missing_dependency_layers = set()

        try:
            from qgis.core import QgsProject
            from qgis.PyQt.QtCore import QTimer

            def check_and_clear_warnings():
                """Check all layers for missing ValueRelation dependencies and clear message bar."""
                if self._form_dependency_warning_shown:
                    return

                try:
                    from .infrastructure.field_utils import get_value_relation_info

                    project = QgsProject.instance()

                    for layer_id, layer in project.mapLayers().items():
                        if not hasattr(layer, 'fields'):
                            continue

                        for field in layer.fields():
                            vr_info = get_value_relation_info(layer, field.name(), check_layer_availability=False)
                            if vr_info and not vr_info.get('layer_available', True):
                                ref_name = vr_info.get('layer_name', '') or 'unknown'
                                self._missing_dependency_layers.add(ref_name)

                    if self._missing_dependency_layers and not self._form_dependency_warning_shown:
                        self._form_dependency_warning_shown = True

                        # 2026-10-17: only FilterMate's own message is replaced (its item is kept).
                        # clearWidgets() removed every message of the bar, other plugins' and
                        # QGIS's included; a match on the layer names could too.
                        bar = self.iface.messageBar()
                        previous = getattr(self, '_dependency_message_item', None)
                        if previous is not None:
                            try:
                                bar.popWidget(previous)
                            except Exception:  # nosec B110 - already closed by the user
                                pass
                            self._dependency_message_item = None

                        # Show a single consolidated info message
                        count = len(self._missing_dependency_layers)
                        layers_list = ', '.join(list(self._missing_dependency_layers)[:3])
                        if count > 3:
                            layers_list += f" (+{count - 3} more)"

                        text = self.tr(f"{count} referenced layer(s) not loaded ({layers_list}). Using fallback display.")
                        try:
                            from qgis.core import Qgis
                            item = bar.createMessage("FilterMate", text)
                            self._dependency_message_item = bar.pushWidget(item, Qgis.MessageLevel.Info)
                        except Exception:  # nosec B110 - fall back on a plain message
                            bar.pushInfo("FilterMate", text)

                        logger.info(
                            f"FilterMate: {count} referenced layer(s) not loaded. "
                            f"ValueRelation fallback active: {', '.join(self._missing_dependency_layers)}"
                        )

                except Exception as e:
                    logger.debug(f"FilterMate: Dependency check error (non-critical): {e}")

            def on_project_read(*args):
                """Handler for project read signal - reset state and schedule check."""
                # Reset state for new project
                self._form_dependency_warning_shown = False
                self._missing_dependency_layers = set()
                # Schedule check after QGIS warnings have appeared (project load is async)
                self._dependency_check_timer.start(2000)

            # 2026-10-17: a timer of the plugin, stopped in unload (QTimer.singleShot
            # could not be canceled: it ran on an unloaded plugin).
            self._dependency_check_timer = QTimer()
            self._dependency_check_timer.setSingleShot(True)
            self._dependency_check_timer.timeout.connect(check_and_clear_warnings)

            # Connect to project read signal for future project loads
            # Store reference to avoid garbage collection and allow disconnection
            self._on_project_read_handler = on_project_read
            QgsProject.instance().readProject.connect(on_project_read)

            # Also check now for already loaded project (e.g., plugin activated after project load)
            self._dependency_check_timer.start(1500)

        except Exception as e:
            logger.debug(f"FilterMate: Message filter setup note: {e}")

    def _check_geometry_validation_settings(self):
        """Check QGIS geometry validation settings and warn user if not disabled.

        FilterMate works best when QGIS's invalid geometry filtering is disabled
        (set to "Off"). When enabled, QGIS may filter out features with invalid
        geometries before FilterMate can process them, leading to missing features
        in exports and filters.

        This method checks the current setting and offers to disable it if needed,
        with an explanation of why this is recommended.
        """
        try:
            from qgis.core import QgsSettings

            # Get current geometry validation setting
            # Values: 0 = Off, 1 = QGIS validation, 2 = GEOS validation
            settings = QgsSettings()
            current_value = settings.value("qgis/digitizing/validate_geometries", 0, type=int)

            if current_value != 0:
                # Setting is not "Off" - need to warn user
                validation_modes = {
                    1: "QGIS",
                    2: "GEOS"
                }
                current_mode = validation_modes.get(current_value, str(current_value))

                title = self.tr("Geometry validation setting")

                message = self.tr(
                    "The QGIS setting 'Invalid features filtering' is currently "
                    "set to '{mode}'.\n\n"
                    "FilterMate recommends disabling this setting (value 'Off') "
                    "for the following reasons:\n\n"
                    "• Features with invalid geometries could be "
                    "silently excluded from exports and filters\n"
                    "• FilterMate handles geometry validation internally "
                    "with automatic repair options\n"
                    "• Some legitimate data may have geometries considered "
                    "as 'invalid' according to strict OGC rules\n\n"
                    "Do you want to disable this setting now?\n\n"
                    "• Yes: Disable filtering (recommended for FilterMate)\n"
                    "• No: Keep current setting"
                ).format(mode=current_mode)

                reply = QMessageBox.question(
                    self.iface.mainWindow(),
                    title,
                    message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes
                )

                if reply == QMessageBox.StandardButton.Yes:
                    # Disable geometry validation
                    settings.setValue("qgis/digitizing/validate_geometries", 0)
                    logger.info("Geometry validation disabled by user via FilterMate startup check")
                    self.iface.messageBar().pushSuccess(
                        "FilterMate",
                        self.tr("Invalid geometry filtering disabled successfully.")
                    )
                else:
                    # User declined - just log and show info
                    logger.info(f"User declined to disable geometry validation (current: {current_mode})")
                    self.iface.messageBar().pushWarning(
                        "FilterMate",
                        self.tr("Invalid geometry filtering not modified. "
                               "Some features may be excluded from exports.")
                    )
            else:
                logger.debug("Geometry validation already disabled (Off) - no action needed")

        except Exception as e:
            logger.warning(f"Error checking geometry validation settings: {e}")
            # Don't block plugin initialization if check fails

    def _init_extensions(self):
        """Discover and initialize FilterMate extensions (v5.0).

        Extensions are optional modules (e.g., QFieldCloud) that add
        functionality without modifying core FilterMate code.
        If no extensions are found or all fail, FilterMate works normally.
        """
        try:
            from .extensions import get_extension_registry

            registry = get_extension_registry()
            discovered = registry.discover_extensions()

            if discovered:
                logger.info("FilterMate: Discovered %d extension(s): %s",
                           len(discovered), ', '.join(discovered))

                # Initialize all available extensions
                results = registry.initialize_all(self.iface)
                for ext_id, success in results.items():
                    if success:
                        logger.info("FilterMate: Extension '%s' initialized", ext_id)
                    else:
                        logger.debug("FilterMate: Extension '%s' not available", ext_id)

                # Create UI for initialized extensions
                ui_results = registry.create_all_ui(self.toolbar, self.menu)
                for ext_id, actions in ui_results.items():
                    if actions:
                        self.actions.extend(actions)
                        logger.debug("FilterMate: Extension '%s' added %d UI action(s)",
                                    ext_id, len(actions))
            else:
                logger.debug("FilterMate: No extensions found")

        except Exception as e:
            logger.warning("FilterMate: Extension system error: %s", e)
            # Extension failure must never block core FilterMate

    def initProcessing(self):
        """Register the Processing provider (called by QGIS for ``qgis_process``, and by initGui).

        ``metadata.txt`` declares ``hasProcessingProvider=yes``: ``qgis_process``
        loads the plugin without a GUI (``iface`` is None) and calls this method
        only, so the FilterMate algorithms and models run from the command line.
        """
        if self.processing_provider is None:
            self._register_processing_provider()

    def _register_processing_provider(self):
        """Register FilterMate's algorithms in the QGIS Processing Toolbox.

        Best-effort: a failure here must never block core FilterMate loading.
        """
        try:
            from qgis.core import QgsApplication
            from .processing.provider import FilterMateProcessingProvider

            if QgsApplication.processingRegistry().providerById("filtermate") is not None:
                logger.debug("FilterMate: Processing provider already registered")
                return

            self.processing_provider = FilterMateProcessingProvider()
            QgsApplication.processingRegistry().addProvider(self.processing_provider)
            logger.debug("FilterMate: Processing provider registered")
        except Exception as e:
            logger.warning("FilterMate: Could not register Processing provider: %s", e)
            self.processing_provider = None

    def _init_extensions_dockwidget_ui(self):
        """Inject extension UI into the FilterMate dockwidget.

        Called after the dockwidget is created and shown, allowing extensions
        to add buttons/widgets inside the dockwidget (e.g., in the action bar).
        """
        if not self.app or not self.app.dockwidget:
            return
        try:
            from .extensions import get_extension_registry

            registry = get_extension_registry()
            dw_results = registry.create_all_dockwidget_ui(self.app.dockwidget)
            for ext_id, widgets_list in dw_results.items():
                if widgets_list:
                    logger.debug(
                        "FilterMate: Extension '%s' added %d dockwidget widget(s)",
                        ext_id, len(widgets_list),
                    )

            # Register dynamically-injected extension buttons in widgets dict
            dw = self.app.dockwidget
            if (hasattr(dw, 'pushButton_action_qfieldcloud')
                    and dw.pushButton_action_qfieldcloud is not None
                    and hasattr(dw, 'widgets')
                    and 'ACTION' in dw.widgets
                    and 'QFIELDCLOUD' not in dw.widgets['ACTION']):
                # Only register if the extension is actually enabled
                ext_enabled = True
                try:
                    ext_cfg = dw.CONFIG_DATA.get('EXTENSIONS', {}).get('qfieldcloud', {})
                    from .config.config import _get_option_bool
                    ext_enabled = _get_option_bool(ext_cfg.get('enabled'), True)
                except Exception:  # nosec B110 - best-effort config read; defaults to enabled
                    pass
                if ext_enabled:
                    dw.widgets['ACTION']['QFIELDCLOUD'] = {
                        'TYPE': 'PushButton',
                        'WIDGET': dw.pushButton_action_qfieldcloud,
                        'SIGNALS': [],
                        'ICON': None,
                    }
                    if hasattr(dw, 'select_tabTools_index'):
                        dw.select_tabTools_index()
                else:
                    # Extension disabled — hide and remove the button
                    dw.pushButton_action_qfieldcloud.hide()
                    dw.pushButton_action_qfieldcloud.setParent(None)
                    dw.pushButton_action_qfieldcloud = None
                    logger.info("QFieldCloud button hidden (extension disabled)")
            if hasattr(dw, 'apply_section_options'):
                dw.apply_section_options()  # a button of EXPORTING made now goes with the section turned off
        except Exception as e:
            logger.warning("FilterMate: Extension dockwidget UI error: %s", e)

    def _teardown_extensions(self):
        """Teardown all extensions on plugin unload."""
        try:
            from .extensions import get_extension_registry
            registry = get_extension_registry()
            registry.teardown_all()
            logger.debug("FilterMate: Extensions torn down")
        except Exception as e:
            logger.debug("FilterMate: Extension teardown error: %s", e)

    def _connect_auto_activation_signals(self):
        """Connect signals to handle project changes and reload layers.

        Connects projectRead, newProjectCreated, cleared, and layersAdded signals to automatically
        activate the plugin when layers are available. The layersAdded signal is now
        connected with proper guards to avoid freeze issues when the plugin is already active.

        The cleared signal is connected to handle project close/clear events, which ensures
        proper cleanup of plugin state when user creates a new project or closes current one.

        This behavior can be disabled by setting APP.AUTO_ACTIVATE.value to false in the configuration.
        """
        # Check if auto-activation is enabled in configuration
        from .config.config import ENV_VARS
        config_data = ENV_VARS.get('CONFIG_DATA', {})
        # Support both uppercase (config.default.json) and lowercase (migrated config.json) keys
        app_config = config_data.get('APP', config_data.get('app', {}))
        auto_activate_config = app_config.get('AUTO_ACTIVATE', app_config.get('auto_activate', {}))
        auto_activate_enabled = auto_activate_config.get('value', False)  # Default to False to prevent auto-open

        if not auto_activate_enabled:
            # 2026-09-13: the project signals stay connected. They also drive
            # the reload of an ACTIVE plugin when another project is opened
            # (_handle_project_change); auto-opening the panel is gated
            # separately in the handlers. Without them the plugin only saw a
            # project switch through layersAdded/allLayersRemoved and kept the
            # previous project's layers, favorites and source layer.
            logger.info("FilterMate: Auto-activation disabled in configuration (project change signals stay connected)")

        if not self._auto_activation_signals_connected:
            from qgis.core import QgsProject
            from qgis.PyQt.QtCore import QTimer

            # Store weakref and safe callbacks for proper disconnection
            # STABILITY FIX: Use weakref to prevent access violations when timer fires after object destruction
            weak_self = weakref.ref(self)

            def safe_auto_activate():
                strong_self = weak_self()
                if strong_self is not None:
                    strong_self._auto_activate_plugin()

            def safe_project_cleared():
                strong_self = weak_self()
                if strong_self is not None:
                    strong_self._handle_project_cleared()

            def safe_layers_added(layers):
                strong_self = weak_self()
                if strong_self is not None:
                    strong_self._auto_activate_for_new_layers(layers)

            # _auto_activate_plugin handles both inactive (activates) and active (reinitializes) states
            self._project_read_connection = lambda: QTimer.singleShot(100, safe_auto_activate)
            self._new_project_connection = lambda: QTimer.singleShot(100, safe_auto_activate)

            # NEW: Connect to cleared signal for proper cleanup on project close/new
            # This ensures plugin state is properly reset when project is cleared
            self._project_cleared_connection = safe_project_cleared

            # NEW: Connect layersAdded to handle the case where user loads a layer
            # into an empty project (no projectRead signal in that case)
            # The guard in _auto_activate_for_new_layers ensures this only triggers
            # when plugin is NOT active, avoiding freeze issues
            self._layers_added_connection = safe_layers_added

            # Auto-reload when a project is opened
            self.iface.projectRead.connect(self._project_read_connection)
            # Auto-reload when a new project is created
            self.iface.newProjectCreated.connect(self._new_project_connection)
            # Auto-activate when layers are added to an empty project
            QgsProject.instance().layersAdded.connect(self._layers_added_connection)
            # NEW: Handle project cleared/closed
            QgsProject.instance().cleared.connect(self._project_cleared_connection)

            self._auto_activation_signals_connected = True
            logger.debug("FilterMate: Auto-activation signals connected (projectRead, newProjectCreated, layersAdded, cleared)")

    def _disconnect_auto_activation_signals(self):
        """Disconnect auto-activation signals if they were connected.

        Called when AUTO_ACTIVATE is disabled or when unloading the plugin.
        """
        if self._auto_activation_signals_connected:
            try:
                from qgis.core import QgsProject

                if self._project_read_connection:
                    self.iface.projectRead.disconnect(self._project_read_connection)
                    self._project_read_connection = None
                if self._new_project_connection:
                    self.iface.newProjectCreated.disconnect(self._new_project_connection)
                    self._new_project_connection = None
                if hasattr(self, '_layers_added_connection') and self._layers_added_connection:
                    QgsProject.instance().layersAdded.disconnect(self._layers_added_connection)
                    self._layers_added_connection = None
                # NEW: Disconnect cleared signal
                if hasattr(self, '_project_cleared_connection') and self._project_cleared_connection:
                    try:
                        QgsProject.instance().cleared.disconnect(self._project_cleared_connection)
                    except (TypeError, RuntimeError):
                        pass  # Signal may already be disconnected
                    self._project_cleared_connection = None

                self._auto_activation_signals_connected = False
                logger.debug("FilterMate: Auto-activation signals disconnected")
            except Exception as e:
                logger.warning(f"FilterMate: Error disconnecting auto-activation signals: {e}")

    def _handle_project_cleared(self):
        """Handle project cleared signal.

        Called when the current project is cleared (new project created, project closed).
        This ensures proper cleanup of plugin state to prevent stale references.
        """
        logger.info("FilterMate: Project cleared signal received - cleaning up plugin state")

        if not self.app:
            return

        try:
            # 2026-11-24: the debounced layersAdded of the project closed would register layers (and bind a project,
            # ensure_project_bound) during the event loop QGIS runs between closing a project and reading the next
            self.app._stop_pending_layer_additions()

            # Reset all protection flags
            if hasattr(self.app, '_set_loading_flag'):
                self.app._set_loading_flag(False)
            if hasattr(self.app, '_set_initializing_flag'):
                self.app._set_initializing_flag(False)

            # Cancel pending tasks
            if hasattr(self.app, '_safe_cancel_all_tasks'):
                self.app._safe_cancel_all_tasks()

            # Clear the add_layers queue
            if hasattr(self.app, '_add_layers_queue'):
                self.app._add_layers_queue.clear()
                self.app._pending_add_layers_tasks = 0

            # 2026-12-08 (H1): the steps of the vector filters of the project closed are not the next one's
            if hasattr(self.app, 'forget_filter_history'):
                self.app.forget_filter_history()

            # Clear PROJECT_LAYERS
            if hasattr(self.app, 'PROJECT_LAYERS'):
                self.app.PROJECT_LAYERS = {}

            # Reset dockwidget state
            if self.app.dockwidget:
                self.app.dockwidget.current_layer = None
                self.app.dockwidget.has_loaded_layers = False
                self.app.dockwidget.PROJECT_LAYERS = {}
                self.app.dockwidget._plugin_busy = False
                self.app.dockwidget._updating_layers = False

                # Clear combobox safely
                try:
                    if hasattr(self.app.dockwidget, 'comboBox_filtering_current_layer'):
                        # No clear(): QComboBox.clear() on a QgsMapLayerComboBox
                        # empties its proxy model for good (the combo showed 0
                        # layers after every project switch, 2026-09-14).
                        self.app.dockwidget.comboBox_filtering_current_layer.setLayer(None)
                except Exception as e:
                    logger.debug(f"Error clearing layer combobox on project cleared: {e}")

                # CRITICAL FIX: Clear QgsFeaturePickerWidget to prevent access violation
                # The widget has an internal timer that triggers scheduledReload which
                # creates QgsVectorLayerFeatureSource - if the layer is invalid/destroyed,
                # this causes a Windows fatal exception (access violation).
                # See stack trace: QgsFeaturePickerModelBase::scheduledReload -> QgsVectorLayerFeatureSource
                try:
                    if hasattr(self.app.dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
                        self.app.dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                except Exception as e:
                    logger.debug(f"Error clearing FeaturePickerWidget on project cleared: {e}")

                # Update indicator to show waiting state
                if hasattr(self.app.dockwidget, 'backend_indicator_label') and self.app.dockwidget.backend_indicator_label:
                    self.app.dockwidget.backend_indicator_label.setText("...")
                    self.app.dockwidget.backend_indicator_label.setStyleSheet(  # FilterMate 5 design: waiting badge
                        "QLabel#label_backend_indicator{color:#141414;background-color:#bdbdbd;font-size:8pt;"
                        "font-weight:600;padding:3px 10px;border-radius:4px;border:none;}")

                # Disable UI while waiting for new layers
                if hasattr(self.app.dockwidget, 'set_widgets_enabled_state'):
                    self.app.dockwidget.set_widgets_enabled_state(False)

        except Exception as e:
            logger.warning(f"FilterMate: Error during project cleared cleanup: {e}")

        # 2026-11-24: the database stayed bound to the project closed — its favorites listed in the new project,
        # and favorites and layer settings made there stored under the closed project's id. Nothing is bound until
        # the next project is (projectRead / newProjectCreated, _auto_activate_plugin), or a favorite or a layer
        # added binds the project on screen (ensure_project_bound). Not here: QGIS opening a project clears it, runs
        # the event loop, then reads it (a binding then took the unsaved project of before the reading).
        self.app.unbind_project()

    def _auto_activate_for_new_layers(self, layers):
        """Handle layersAdded signal specifically for auto-activation.

        This method is called when layers are added to the project. It only
        activates the plugin if it's not already active, avoiding the freeze
        issues that occurred when processing layersAdded during active state.

        Args:
            layers: List of QgsMapLayer that were just added
        """
        # CRITICAL: Check if auto-activation is enabled
        from .config.config import ENV_VARS
        config_data = ENV_VARS.get('CONFIG_DATA', {})
        # Support both uppercase (config.default.json) and lowercase (migrated config.json) keys
        app_config = config_data.get('APP', config_data.get('app', {}))
        auto_activate_config = app_config.get('AUTO_ACTIVATE', app_config.get('auto_activate', {}))
        auto_activate_enabled = auto_activate_config.get('value', False)  # Default to False to prevent auto-open

        if not auto_activate_enabled:
            logger.debug("FilterMate: Auto-activation disabled, skipping layersAdded auto-activation")
            return

        from qgis.core import QgsVectorLayer
        from qgis.PyQt.QtCore import QTimer

        # CRITICAL: Only handle this signal when plugin is NOT active
        # When plugin is active, project changes are handled by projectRead/newProjectCreated
        # This avoids the freeze issues documented in known_issues_bugs memory
        if self.pluginIsActive:
            logger.debug("FilterMate: Plugin already active, skipping layersAdded auto-activation")
            return

        # Check if any of the added layers are vector layers
        vector_layers = [layer for layer in layers if isinstance(layer, QgsVectorLayer)]

        if not vector_layers:
            logger.debug("FilterMate: No vector layers in added layers, skipping auto-activation")
            return

        # Plugin not active and vector layers were added - activate it
        # Use QTimer to ensure QGIS is in a stable state before activation
        logger.info(f"FilterMate: Auto-activating plugin via layersAdded ({len(vector_layers)} vector layer(s))")

        # STABILITY: Increased delay to 400ms for better stability
        # Especially important for PostgreSQL layers which need time to initialize connections
        # and for projects with multiple layers being added simultaneously
        # STABILITY FIX: Use weakref to prevent access violations when timer fires after object destruction
        weak_self = weakref.ref(self)

        def safe_run_from_layers_added():
            strong_self = weak_self()
            if strong_self is not None:
                strong_self.run()
        QTimer.singleShot(400, safe_run_from_layers_added)

    def _auto_activate_plugin(self, layers=None):
        """Auto-activate plugin if not already active.

        When called with the plugin inactive:
            - Checks for vector layers in the project
            - If found, activates the plugin by calling run()

        When called with the plugin already active but dockwidget hidden:
            - Shows the dockwidget and processes new layers

        When called with the plugin already active and dockwidget visible:
            - Triggers project reinitialization via FilterMateApp
              to handle project switch (clear old data, load new layers)

        Args:
            layers: Optional list of layers that were just added (from layersAdded signal)
        """
        # CRITICAL: Check if auto-activation is enabled
        from .config.config import ENV_VARS
        config_data = ENV_VARS.get('CONFIG_DATA', {})
        # Support both uppercase (config.default.json) and lowercase (migrated config.json) keys
        app_config = config_data.get('APP', config_data.get('app', {}))
        auto_activate_config = app_config.get('AUTO_ACTIVATE', app_config.get('auto_activate', {}))
        auto_activate_enabled = auto_activate_config.get('value', False)  # Default to False to prevent auto-open

        from qgis.core import QgsProject, QgsVectorLayer
        from qgis.PyQt.QtCore import QTimer

        # If plugin is already active, handle project change.
        # 2026-09-13: this happens whatever the AUTO_ACTIVATE setting, which
        # only governs auto-opening the panel (checked further below).
        if self.pluginIsActive:
            if self.app and hasattr(self.app, 'dockwidget') and self.app.dockwidget:
                # CRITICAL: Skip if app is already initializing a project
                # This prevents multiple calls from projectRead + layersAdded signals
                if hasattr(self.app, '_initializing_project') and self.app._initializing_project:
                    logger.debug("FilterMate: Skipping _auto_activate_plugin - already initializing project")
                    self.app.ensure_project_bound()  # the initialization running binds it, unless it ran before
                    return
                if hasattr(self.app, '_loading_new_project') and self.app._loading_new_project:
                    logger.debug("FilterMate: Skipping _auto_activate_plugin - loading new project")
                    self.app.ensure_project_bound()
                    return

                # CRITICAL: When a new project is loaded while plugin is active,
                # we need to reinitialize the app with the new project data.
                # Use QTimer to defer and avoid blocking during project load.
                logger.info("FilterMate: Project changed while plugin active - deferring reinitialization")
                # STABILITY FIX: Use weakref to prevent access violations
                weak_self = weakref.ref(self)

                def safe_handle_project_change():
                    strong_self = weak_self()
                    if strong_self is not None:
                        strong_self._handle_project_change()
                QTimer.singleShot(200, safe_handle_project_change)  # it binds the project (both of its paths)
                return

        # 2026-11-24 (review): the panel closed (the app kept) or not reinitialized here, the project opened or
        # created is bound now; before, a project opened with the panel closed was never bound: its favorites were
        # not listed when the panel opened again, one added failed, and its layer settings went under the id of the
        # project closed. Here, not on projectRead: a new project from a template is read under the template's
        # file name, which QGIS empties afterwards.
        if self.app:
            self.app.bind_current_project()
        if self.pluginIsActive:
            return

        if not auto_activate_enabled:
            logger.debug("FilterMate: Auto-activation disabled, skipping auto-activation")
            return

        # Plugin not active - check if there are vector layers to activate for
        project = QgsProject.instance()
        vector_layers = [layer for layer in project.mapLayers().values()
                        if isinstance(layer, QgsVectorLayer)]

        if not vector_layers:
            logger.debug("FilterMate: No vector layers found - plugin will not auto-activate")
            return  # No vector layers to process

        # Plugin not active and we have vector layers - activate it
        # Use QTimer to ensure QGIS is in a stable state before activation
        logger.info(f"FilterMate: Auto-activating plugin ({len(vector_layers)} vector layer(s) detected)")
        # Message bar notification removed - too verbose for UX

        # Defer activation to next event loop iteration for stability
        # STABILITY FIX: Use weakref to prevent access violations
        weak_self = weakref.ref(self)

        def safe_run_from_auto_activate():
            strong_self = weak_self()
            if strong_self is not None:
                strong_self.run()
        QTimer.singleShot(50, safe_run_from_auto_activate)

    def _handle_project_change(self):
        """Handle project change when plugin is already active.

        Reinitializes FilterMateApp with new project data without recreating
        the dockwidget. This is called when projectRead signal is emitted
        while the plugin is already active.

        STABILITY IMPROVEMENT: This method now performs a more thorough cleanup
        before reinitializing to prevent stale state issues.
        """
        from qgis.core import QgsProject, QgsVectorLayer
        from qgis.PyQt.QtCore import QTimer

        if not self.app:
            return

        logger.info("FilterMate: _handle_project_change triggered - starting project reinitialization")

        # STABILITY FIX: Check and reset stale flags before processing
        if hasattr(self.app, '_check_and_reset_stale_flags'):
            self.app._check_and_reset_stale_flags()

        # CRITICAL: Check if app is already initializing a project
        if hasattr(self.app, '_initializing_project') and self.app._initializing_project:
            logger.debug("FilterMate: Skipping _handle_project_change - already initializing")
            self.app.ensure_project_bound()  # the initialization running binds it, unless it ran before
            return

        # CRITICAL: Also check if loading is in progress
        if hasattr(self.app, '_loading_new_project') and self.app._loading_new_project:
            logger.debug("FilterMate: Skipping _handle_project_change - loading new project")
            self.app.ensure_project_bound()
            return

        project = QgsProject.instance()
        if not project:
            return

        # STABILITY IMPROVEMENT: Force cleanup of old project state BEFORE reinitializing
        # This prevents stale data from the previous project lingering
        try:
            logger.info("FilterMate: Forcing cleanup of previous project state")

            # 2026-09-13: layersAdded fired during the project read; its
            # debounced add_layers would register the layers a first time
            # right before the full reinitialization below does it again.
            if hasattr(self.app, '_stop_pending_layer_additions'):
                self.app._stop_pending_layer_additions()

            # 1. Cancel any pending tasks
            if hasattr(self.app, '_safe_cancel_all_tasks'):
                self.app._safe_cancel_all_tasks()

            # 2. Clear the add_layers queue to prevent stale operations
            if hasattr(self.app, '_add_layers_queue'):
                self.app._add_layers_queue.clear()
                self.app._pending_add_layers_tasks = 0

            # 3. Reset all state flags using the proper methods
            if hasattr(self.app, '_set_loading_flag'):
                self.app._set_loading_flag(False)
            if hasattr(self.app, '_set_initializing_flag'):
                self.app._set_initializing_flag(False)

            # 4. Clear PROJECT_LAYERS immediately to prevent stale references
            if hasattr(self.app, 'PROJECT_LAYERS'):
                self.app.PROJECT_LAYERS = {}

            # 5. Clear the combobox to prevent access violations
            if (self.app.dockwidget and
                    hasattr(self.app.dockwidget, 'comboBox_filtering_current_layer')):
                try:
                    # No clear(): see _handle_project_cleared
                    self.app.dockwidget.comboBox_filtering_current_layer.setLayer(None)
                except Exception as e:
                    logger.debug(f"Error clearing layer combobox: {e}")

            # 5b. CRITICAL: Clear QgsFeaturePickerWidget to prevent access violation
            # The widget has an internal timer that triggers scheduledReload which
            # creates QgsVectorLayerFeatureSource - if the layer is invalid/destroyed,
            # this causes a Windows fatal exception (access violation).
            if (self.app.dockwidget and
                    hasattr(self.app.dockwidget, 'mFeaturePickerWidget_exploring_single_selection')):
                try:
                    self.app.dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                except Exception as e:
                    logger.debug(f"Error clearing FeaturePickerWidget: {e}")

            # 6. Reset dockwidget layer references
            if self.app.dockwidget:
                self.app.dockwidget.current_layer = None
                self.app.dockwidget.has_loaded_layers = False
                self.app.dockwidget.PROJECT_LAYERS = {}
                self.app.dockwidget._plugin_busy = False
                self.app.dockwidget._updating_layers = False

        except Exception as e:
            logger.warning(f"FilterMate: Error during pre-change cleanup: {e}")

        # Check if there are vector layers in the new project
        vector_layers = [layer for layer in project.mapLayers().values()
                        if isinstance(layer, QgsVectorLayer)]

        if not vector_layers:
            logger.info("FilterMate: New project has no vector layers")
            # Its favorites and settings still belong to it (2026-11-24: the database stayed on the project before)
            self.app.bind_current_project()
            # Only access dockwidget if it exists and has widgets_initialized
            if (self.app.dockwidget and
                hasattr(self.app.dockwidget, 'widgets_initialized') and
                    self.app.dockwidget.widgets_initialized):
                self.app.dockwidget.set_widgets_enabled_state(False)
            return

        logger.info(f"FilterMate: Reinitializing for new project with {len(vector_layers)} vector layers")

        # STABILITY IMPROVEMENT: Use a longer delay for project reinitialization
        # This gives QGIS time to fully load the project and all layers
        # especially important for PostgreSQL layers
        # STABILITY FIX: Use weakref to prevent access violations when timer fires after object destruction
        weak_self = weakref.ref(self)

        def perform_reinitialization():
            strong_self = weak_self()
            if strong_self is None or strong_self.app is None:
                logger.debug("FilterMate: Skipping reinitialization - plugin was unloaded")
                return
            try:
                # Call the existing project initialization handler
                strong_self.app._handle_project_initialization('project_read')
            except Exception as e:
                logger.error(f"FilterMate: Error during project reinitialization: {e}")
                # STABILITY FIX: Reset flags on error to prevent deadlock
                if hasattr(strong_self.app, '_set_loading_flag'):
                    strong_self.app._set_loading_flag(False)
                if hasattr(strong_self.app, '_set_initializing_flag'):
                    strong_self.app._set_initializing_flag(False)

        # STABILITY IMPROVEMENT: Increased delay from immediate to 300ms
        # This ensures all QGIS signals have been processed before we reinitialize
        QTimer.singleShot(300, perform_reinitialization)

    def unload(self):
        """Removes the plugin menu item and icon from QGIS GUI."""

        # print "** UNLOAD FilterMate"

        try:
            self.iface.mapCanvas().contextMenuAboutToShow.disconnect(self._agent_map_menu)
        except (AttributeError, RuntimeError, TypeError):  # canvas gone or never connected
            pass

        from .adapters.public_api.processing_catalogue import close_catalogue
        close_catalogue()
        layer_action = getattr(self, '_processing_layer_action', None)
        if layer_action is not None:
            try:
                layer_action.shutdown()
            except (RuntimeError, AttributeError):
                logger.debug("Could not remove the Processing layer action", exc_info=True)

        try:
            from .adapters.qgis import python_dependencies
            python_dependencies.cancel()
        except Exception as exc:  # nothing may stop the unload
            logger.debug(f"Python dependencies install not canceled: {exc}")
        try:
            from .infrastructure.utils import stall_watch
            stall_watch.shutdown()  # its thread ends at its next look
        except Exception as exc:  # nothing may stop the unload
            logger.debug(f"Stall watch not stopped: {exc}")
        try:
            from .adapters.qgis.point_cloud_layer_adapter import stop_readings
            stop_readings()  # the hidden layers that read a whole cloud
        except Exception as exc:  # nothing may stop the unload
            logger.debug(f"Readings of point clouds not stopped: {exc}")

        # v4.7.0: Emit about_to_unload signal for inter-plugin communication
        if hasattr(self, '_public_api') and self._public_api is not None:
            try:
                self._public_api.about_to_unload.emit()
            except Exception:  # nosec B110 - Best-effort during shutdown
                pass  # Best-effort during shutdown

        # Tear the dock controllers down: they disconnect from the project
        # signals and stop their tasks. removeDockWidget / deleteLater below
        # never send the dock a closeEvent (and closing it only hides it).
        if self.app and self.app.dockwidget:
            self.app.dockwidget.shutdown_agent_panel(unloading=True)
            # The feature picker lets go of its layer and the layer combo box stops signalling first (again below,
            # at its place in the order): putting EXPLORING back makes its page visible, and a picker that still
            # has a layer may start a gather that ends after the unload (the crash of 2026-09-14).
            try:
                dock = self.app.dockwidget
                combo = getattr(dock, 'comboBox_filtering_current_layer', None)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.setLayer(None)
                picker = getattr(dock, 'mFeaturePickerWidget_exploring_single_selection', None)
                if picker is not None:
                    picker.setLayer(None)
            except Exception as e:
                logger.debug(f"FilterMate: layer choosers not cleared before the sections come back: {e}")
            # The sections shown in their own QGIS panel go back to the dock, and their panels go with it. Before
            # the controllers are torn down (2026-11-18): putting a page back changes the open one in the tool box,
            # which makes the dock update its buttons and emit undoRedoStateRequested; that ran on a dock whose
            # controllers were gone. The panels' own deletion (deleteLater) takes the event loop, after the unload.
            try:
                panels = getattr(self.app.dockwidget, '_fm_panels', None)
                if panels is not None:
                    panels.shutdown()
            except Exception as e:
                logger.debug(f"FilterMate: section panels not removed: {e}")
            try:
                integration = getattr(self.app.dockwidget, '_controller_integration', None)
                if integration is not None:
                    integration.teardown()
            except Exception as e:
                logger.debug(f"FilterMate: controllers not torn down on unload: {e}")

            # 2026-10-17: what ties the dock to QGIS objects outliving it (layer tree view,
            # current layer, theme watcher, timers): its closeEvent is never sent here.
            try:
                self.app.dockwidget.release_qgis_connections()
            except Exception as e:
                logger.debug(f"FilterMate: dock connections not released on unload: {e}")

        # The variables manager lets go of the project signals, or one instance stays alive at every
        # reload (audit of 2026-11-24).
        try:
            manager = getattr(self.app, "_variables_manager", None)
            if manager is not None:
                manager.teardown()
        except Exception as e:
            logger.debug(f"FilterMate: variables manager not torn down on unload: {e}")

        # Disconnect project change signals using dedicated method
        self._disconnect_auto_activation_signals()
        if getattr(self, '_selection_colour', None) is not None:
            self._selection_colour.close()
            self._selection_colour = None

        # FilterMate 5: put raster / point cloud layers back on their original
        # source (derived VRT / COPC live in the session cache) and drop the cache.
        # Running FilterMate tasks are canceled first (bounded wait for their
        # files); the hooks go and the cache is closed whatever fails.
        try:
            from .core.services.cross_filter_service import release_coverage_layers
            restored = release_coverage_layers()
            if restored:
                logger.info(f"FilterMate: {restored} raster / point cloud layer(s) restored to their original source")
        except Exception as e:
            logger.debug(f"FilterMate: coverage layers not restored on unload: {e}")

        # Disconnect project read signal for form dependency warnings
        try:
            from qgis.core import QgsProject
            if hasattr(self, '_on_project_read_handler') and self._on_project_read_handler:
                QgsProject.instance().readProject.disconnect(self._on_project_read_handler)
                self._on_project_read_handler = None
                logger.debug("FilterMate: readProject signal disconnected")
        except Exception as e:
            logger.debug(f"FilterMate: Error disconnecting readProject signal: {e}")

        # PERFORMANCE v2.4.0: Clean up PostgreSQL connection pools
        try:
            from .infrastructure.database.connection_pool import cleanup_pools
            cleanup_pools()
            logger.debug("FilterMate: PostgreSQL connection pools cleaned up")
        except ImportError:
            pass  # Connection pool module not available
        except Exception as e:
            logger.debug(f"FilterMate: Error cleaning up connection pools: {e}")

        # CRITICAL: Clear QgsMapLayerComboBox before cleanup to prevent access violations
        if self.app and self.app.dockwidget:
            try:
                if hasattr(self.app.dockwidget, 'comboBox_filtering_current_layer'):
                    # 2026-10-17: signals blocked: layerChanged ran a whole layer change of the
                    # dock being unloaded (current_layer_changed(None))
                    combo = self.app.dockwidget.comboBox_filtering_current_layer
                    combo.blockSignals(True)
                    combo.setLayer(None)
                    logger.debug("FilterMate: Layer combo box reset during unload")
            except Exception as e:
                logger.debug(f"FilterMate: Error clearing layer combo during unload: {e}")

            # CRITICAL: Clear QgsFeaturePickerWidget to prevent access violation
            # The widget has an internal timer that triggers scheduledReload
            try:
                if hasattr(self.app.dockwidget, 'mFeaturePickerWidget_exploring_single_selection'):
                    self.app.dockwidget.mFeaturePickerWidget_exploring_single_selection.setLayer(None)
                    logger.debug("FilterMate: FeaturePickerWidget cleared during unload")
            except Exception as e:
                logger.debug(f"FilterMate: Error clearing FeaturePickerWidget during unload: {e}")

        # 2026-09-14: remove and delete the panel on unload. It used to stay
        # alive (hidden) after a plugin reload; a feature-picker gather still
        # running on a PostgreSQL layer then finished after the project was
        # cleared and crashed QGIS (access violation in
        # QgsFeaturePickerModelBase::endUpdate).
        if self.app and self.app.dockwidget:
            try:
                self.iface.removeDockWidget(self.app.dockwidget)
            except Exception as e:
                logger.debug(f"FilterMate: removeDockWidget skipped: {e}")
            try:
                self.app.dockwidget.deleteLater()
                logger.debug("FilterMate: dock widget scheduled for deletion")
            except Exception as e:
                logger.debug(f"FilterMate: dock widget deletion skipped: {e}")

        # v5.0: Teardown extensions before core cleanup
        self._teardown_extensions()

        # Unregister the Processing provider
        if self.processing_provider is not None:
            try:
                from qgis.core import QgsApplication
                QgsApplication.processingRegistry().removeProvider(self.processing_provider)
                logger.debug("FilterMate: Processing provider unregistered")
            except Exception as e:
                logger.debug(f"FilterMate: Error unregistering Processing provider: {e}")
            self.processing_provider = None

        # Nettoyer les ressources de l'application FilterMate
        if self.app:
            self.app.cleanup()

        stream_copy_actions = getattr(self, '_stream_copy', None)
        if stream_copy_actions is not None:
            try:
                stream_copy_actions.stop()
            except Exception as exc:  # nothing may stop the unload
                logger.debug(f"Local copies not stopped: {exc}")
            self._stream_copy = None

        for timer_name in ('_stale_cache_timer', '_dependency_check_timer'):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
                setattr(self, timer_name, None)

        for action in self.actions:
            self.iface.removePluginVectorMenu(
                getattr(self, '_vector_menu_name', self.menu),
                action)
            self.iface.removeToolBarIcon(action)
        # remove the toolbar: 2026-10-17, addToolBar() put it in the main window and
        # removeToolBarIcon() only acts on the Plugins toolbar: an empty "FilterMate"
        # toolbar stayed after each reload.
        toolbar = getattr(self, 'toolbar', None)
        if toolbar is not None:
            try:
                self.iface.mainWindow().removeToolBar(toolbar)
                toolbar.deleteLater()
            except RuntimeError as e:  # already deleted with the main window
                logger.debug(f"FilterMate: toolbar not removed: {e}")
        self.toolbar = None

        # the translator installed by __init__ / reload_translator
        translator = getattr(self, 'translator', None)
        if translator is not None:
            QCoreApplication.removeTranslator(translator)
            self.translator = None

        # The deferred callbacks (perform_reinitialization...) test it: an unloaded plugin has no app.
        self.app = None
        self.pluginIsActive = False

        # Last: QGIS removes after unload() only the modules it tracked, by their own names.
        try:
            package = __name__.split('.')[0]
            removed = _forget_module_aliases(package, _qgis_tracked_modules(package))
            logger.debug(f"FilterMate: {len(removed)} module name(s) QGIS would keep released")
        except Exception as e:  # never fail an unload on this
            logger.debug(f"FilterMate: module aliases not released: {e}")

    # --------------------------------------------------------------------------

    def _adopt_reset_config(self, config_data):
        """Give the panel's config dict the reset values, in place.

        FilterMateApp.save_project_variables writes that dict to config.json at the end of
        every layer task: without this, the old settings were written back before the
        restart. CURRENT_PROJECT, the open project's state (live PostgreSQL connection),
        is kept.
        """
        import copy
        dockwidget = getattr(self.app, 'dockwidget', None) if self.app else None
        live = getattr(dockwidget, 'CONFIG_DATA', None)
        if not isinstance(live, dict) or not isinstance(config_data, dict) or live is config_data:
            return
        kept = {key: live[key] for key in ("CURRENT_PROJECT",) if key in live}
        live.clear()
        for key, value in config_data.items():
            live[key] = kept.pop(key) if key in kept else copy.deepcopy(value)
        live.update(kept)

    def reset_configuration(self):
        """Reset the configuration to default values and the layer database.

        This method:
        1. Copies config.default.json over the active config.json (QGIS profile)
        2. Deletes the cache database and the layer data of the layer database
           (properties, filter history), keeping the favorites stored there
        3. Prompts user to restart QGIS for changes to take effect
        """
        from qgis.PyQt.QtWidgets import QMessageBox

        # Ask for confirmation
        reply = QMessageBox.question(
            self.iface.mainWindow(),
            self.tr('Reset Configuration'),
            self.tr('Are you sure you want to reset to the default configuration?\n\n'
                   'This will:\n'
                   '- Restore default settings\n'
                   '- Delete the layer database\n\n'
                   'QGIS must be restarted to apply the changes.'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            from .config.config import ENV_VARS, init_env_vars, reset_config_to_default
            default_config_file = os.path.join(self.plugin_dir, 'config', 'config.default.json')

            # Copy the default config over the active one (QGIS profile), the file read at
            # startup: the copy over config/config.json in the plugin folder reset nothing.
            if os.path.exists(default_config_file):
                if "CONFIG_JSON_PATH" not in ENV_VARS:
                    init_env_vars()
                if not reset_config_to_default():
                    raise OSError(f"default configuration not copied to {ENV_VARS.get('CONFIG_JSON_PATH')}")
                self.iface.messageBar().pushSuccess(
                    "FilterMate",
                    self.tr("Configuration reset successfully.")
                )
            else:
                self.iface.messageBar().pushWarning(
                    "FilterMate",
                    self.tr("Default configuration file not found.")
                )
                return

            # Re-initialize to get current paths
            try:
                init_env_vars()
                self._adopt_reset_config(ENV_VARS.get("CONFIG_DATA"))
                plugin_config_dir = ENV_VARS.get("PLUGIN_CONFIG_DIRECTORY", "")

                if plugin_config_dir and os.path.isdir(plugin_config_dir):
                    # The cache database is deleted. The layer database also holds the
                    # favorites: only its layer properties and filter history are deleted
                    # (removing every .db / .sqlite file of the folder lost the favorites).
                    # FilterMate 4.x also kept it in ~/.filtermate
                    for cache_dir in (plugin_config_dir, os.path.join(os.path.expanduser("~"), ".filtermate")):
                        filename = LEGACY_CACHE_DB_NAME
                        db_path = os.path.join(cache_dir, filename)
                        if os.path.exists(db_path):
                            try:
                                os.remove(db_path)
                                self.iface.messageBar().pushInfo(
                                    "FilterMate",
                                    self.tr(f"Database deleted: {filename}")
                                )
                            except OSError as e:
                                self.iface.messageBar().pushWarning(
                                    "FilterMate",
                                    self.tr(f"Unable to delete {filename}: {e}")
                                )
                    filename = LAYER_DATABASE_NAME
                    db_path = os.path.join(plugin_config_dir, filename)
                    if os.path.exists(db_path):
                        try:
                            _clear_layer_database(db_path)
                        except Exception as e:  # sqlite3.Error: locked or damaged database
                            self.iface.messageBar().pushWarning(
                                "FilterMate",
                                self.tr(f"Unable to delete {filename}: {e}")
                            )
            except Exception:  # nosec B110 - Non-critical error, config was already reset
                # Non-critical error, config was already reset
                pass

            # Prompt to restart QGIS
            QMessageBox.information(
                self.iface.mainWindow(),
                self.tr('Restart required'),
                self.tr('The configuration has been reset.\n\n'
                       'Please restart QGIS to apply the changes.')
            )

        except Exception as e:
            logger.error(f"Configuration reset failed: {e}", exc_info=True)
            self.iface.messageBar().pushCritical(
                "FilterMate",
                self.tr("The configuration could not be reset. Check that the plugin folder is writable, "
                        "then try again. Details in filtermate.log.")
            )

    def _show_discord_welcome(self):
        """Show a one-time welcome dialog inviting the user to join the Discord server."""
        settings = QSettings()
        if settings.value('FilterMate/discord_welcome_dismissed', False, type=bool):
            return

        DISCORD_URL = "https://discord.com/channels/1470496084441825303/1470497580520571133"

        dlg = QDialog(self.iface.mainWindow())
        dlg.setWindowTitle("FilterMate")
        dlg.setMinimumWidth(420)  # a minimum, not a fixed width: long translations and HiDPI fonts may need more
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 20)

        # --- Header with logo ---
        header = QHBoxLayout()
        logo_label = QLabel()
        logo_path = os.path.join(self.plugin_dir, 'icons', 'icon.png')
        if os.path.exists(logo_path):
            logo_label.setPixmap(QPixmap(logo_path).scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        title_label = QLabel("<h2 style='margin:0;'>FilterMate</h2>")
        header.addWidget(logo_label)
        header.addWidget(title_label)
        header.addStretch()
        layout.addLayout(header)

        # --- Welcome text ---
        text = QLabel(self.tr(
            "<p style='font-size:13px;'>"
            "Thank you for using <b>FilterMate</b>!<br>"
            "Join our Discord community to:</p>"
            "<ul style='margin-left:10px; font-size:12px;'>"
            "<li>Get help and support</li>"
            "<li>Report bugs and issues</li>"
            "<li>Suggest new features</li>"
            "<li>Share tips with other users</li>"
            "</ul>"
        ))
        text.setWordWrap(True)
        layout.addWidget(text)

        # --- Discord button ---
        discord_btn = QPushButton()
        discord_btn.setText(self.tr("  Join us on Discord"))
        discord_icon_path = os.path.join(self.plugin_dir, 'icons', 'discord.svg')
        if os.path.exists(discord_icon_path):
            discord_btn.setIcon(QIcon(discord_icon_path))
            discord_btn.setIconSize(QSize(22, 22))
        discord_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        discord_btn.setStyleSheet(
            "QPushButton {"
            "  background-color: #5865F2; color: white; border: none;"
            "  border-radius: 6px; padding: 10px 20px;"
            "  font-size: 14px; font-weight: bold;"
            "}"
            "QPushButton:hover { background-color: #4752C4; }"
            "QPushButton:pressed { background-color: #3C45A5; }"
        )
        discord_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DISCORD_URL)))
        layout.addWidget(discord_btn)

        # --- Checkbox + Close ---
        bottom = QHBoxLayout()
        cb = QCheckBox(self.tr("Don't show this again"))
        bottom.addWidget(cb)
        bottom.addStretch()
        close_btn = QPushButton(self.tr("Close"))
        close_btn.clicked.connect(dlg.accept)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

        dlg.exec()

        if cb.isChecked():
            settings.setValue('FilterMate/discord_welcome_dismissed', True)

    def _chat_of_agent(self):
        """The chat of the AGENT section, the panel opened first; None, said in the message bar, when the section
        is turned off: the setup and the tour are told in its thread."""
        if not self.pluginIsActive or not self.app or not getattr(self.app, 'dockwidget', None):
            self._from_menu = True  # run() leaves what its dialog asked to the entry that opened the panel
            try:
                self.run()
            finally:
                self._from_menu = False
        dock = getattr(self.app, 'dockwidget', None) if self.app else None
        if dock is not None and not dock.isVisible():
            dock.show()
        chat = getattr(dock, '_agent_chat', None) if dock is not None else None
        if chat is None:
            self.iface.messageBar().pushInfo(
                "FilterMate", self.tr("The AGENT section is turned off: turn on APP.OPTIONS.AGENT.enabled in the "
                                      "configuration, then restart QGIS."))
        return chat

    def _agent_map_menu(self, menu, event):
        """Offer the clicked point in the format of a Processing point parameter."""
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsProject

        if not self._agent_section_on():
            return
        point = event.originalMapPoint()
        crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        if not crs.isValid():
            return
        if not crs.authid():
            # A custom canvas CRS without an authority ID cannot be identified in a draft.
            wgs84 = QgsCoordinateReferenceSystem('EPSG:4326')
            try:
                point = QgsCoordinateTransform(crs, wgs84, QgsProject.instance()).transform(point)
            except QgsCsException:
                return
            crs = wgs84
        if not (isfinite(point.x()) and isfinite(point.y())):
            return
        coordinates = f'{point.x():.12g},{point.y():.12g} [{crs.authid()}]'
        action = menu.addAction(self.tr("Insert coordinates into Agent"))
        action.triggered.connect(lambda: self._insert_agent_coordinates(coordinates))

    def _insert_agent_coordinates(self, coordinates: str) -> None:
        chat = self._chat_of_agent()
        if chat is not None:
            chat.insert_map_coordinates(coordinates)

    def setup_with_agent(self):
        """Vector > FilterMate > Set up FilterMate: the panel opened, then the setup started in the AGENT thread
        (cards of choices, no model; the name dates from the setup a model asked)."""
        chat = self._chat_of_agent()
        self._setup_asked = False  # asked in the dialog of what is new too: started once, here
        if chat is not None:
            chat.start_setup()

    def show_how_it_works(self):
        """Vector > FilterMate > How FilterMate works: the panel opened, then the tour told in the AGENT thread.
        The setup instead, when the dialog of what is new, shown on the way, was answered *Set up FilterMate*:
        the last word, and both would be written in the same thread."""
        chat = self._chat_of_agent()
        asked, self._setup_asked = getattr(self, '_setup_asked', False), False
        if chat is None:
            return
        if asked:
            chat.start_setup()
        else:
            chat.show_tour()

    def _agent_section_on(self) -> bool:
        """``APP.OPTIONS.AGENT.enabled``, as the panel reads it; on when it cannot be read."""
        try:
            from .config.config import ENV_VARS
            from .ui.controllers.agent_chat_controller import agent_enabled
            dock = getattr(self.app, 'dockwidget', None)
            return bool(agent_enabled(getattr(dock, 'CONFIG_DATA', ENV_VARS.get('CONFIG_DATA', {}))))
        except Exception:
            return True

    WHATS_NEW_VERSION = 6

    FIRST_OPENING_KEY = 'FilterMate/first_opening_pending'

    def _first_install(self) -> bool:
        """Whether this profile of QGIS never had FilterMate: no configuration file yet, and neither of the two
        dialogs shown once ever recorded. To ask in the constructor: the start of the plugin writes config.json.
        False when it cannot be told (the dialogs are then shown as they always were)."""
        try:
            settings = QSettings()
            if settings.contains('FilterMate/whats_new_seen') or settings.contains(
                    'FilterMate/discord_welcome_dismissed'):
                return False
            # The file of the profile as well: it may name another folder for the configuration (a profile of QGIS 4
            # that shares the one of QGIS 3), whose own file is not written yet or was removed.
            return not any(os.path.exists(path) for path in (get_config_json_path(), get_profile_config_json_path()))
        except Exception:
            logger.debug("FilterMate: a first install could not be told", exc_info=True)
            return False

    def _note_first_install(self) -> None:
        """A first install: nothing is new for someone who arrives (2026-12-23). What changed up to this version
        is kept as seen, so the dialog of what is new comes with the next update only; and the first opening of
        the panel is kept as due, whenever it comes (QGIS may be closed before the panel is ever opened)."""
        try:
            if self._first_install():
                settings = QSettings()
                settings.setValue('FilterMate/whats_new_seen', self.WHATS_NEW_VERSION)
                settings.setValue(self.FIRST_OPENING_KEY, True)
        except Exception:
            logger.debug("FilterMate: a first install could not be noted", exc_info=True)

    def _first_opening(self) -> bool:
        """True once: the panel opens for the first time since a first install. No dialog stands before it (what is
        new was kept as seen, the Discord invitation waits for the first opening of a later session of QGIS)."""
        settings = QSettings()
        if not settings.value(self.FIRST_OPENING_KEY, False, type=bool):
            return False
        settings.remove(self.FIRST_OPENING_KEY)
        self._setup_asked = False
        return True

    def _show_whats_new(self) -> bool:
        """Present once what changed in how FilterMate is set up and laid out (the setup with no model, the
        sections as panels of QGIS); True when shown. ``_setup_asked`` is set when its button *Set up FilterMate*
        was clicked: run() starts the setup once the AGENT section is there."""
        self._setup_asked = False
        settings = QSettings()
        try:
            seen = int(settings.value('FilterMate/whats_new_seen', 0) or 0)
        except (TypeError, ValueError):
            seen = 0
        if seen >= self.WHATS_NEW_VERSION:
            return False
        settings.setValue('FilterMate/whats_new_seen', self.WHATS_NEW_VERSION)

        page = 'guide.fr.html' if getattr(self, '_current_locale', 'en') == 'fr' else 'guide.html'
        guide_url = f"https://www.filtermate.cloud/{page}#interface"

        dlg = QDialog(self.iface.mainWindow())
        dlg.setWindowTitle(self.tr("What's new in FilterMate"))
        dlg.setMinimumWidth(460)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 20)

        text = QLabel(self.tr(
            "<p style='font-size:13px;'><b>A rail lists the sections of FilterMate, a section can be a panel of "
            "QGIS, and the setup needs no AI model.</b></p>"
            "<ul style='margin-left:10px; font-size:12px;'>"
            "<li><b>Set up FilterMate</b> asks a few choices: the sections you use, your data, the look, where "
            "the sections and their buttons go. It shows every setting before and after, and sends nothing "
            "anywhere.</li>"
            "<li><b>A rail of sections</b> in each stack of the panel: click a chip to open its section, drag "
            "it to put the sections in another order.</li>"
            "<li><b>Sections as panels</b>, when you ask for it (by default they all stay in the FilterMate "
            "panel): right-click the chip of AGENT, FILTERING, EXPORTING or CONFIGURATION to open it in its "
            "own panel of QGIS. Right-click the title of a panel to group it with another one, as tabs, or to "
            "merge it back into FilterMate.</li>"
            "<li><b>Buttons under each section</b>, and FILTERING or EXPORTING turned off when you do not use "
            "them.</li>"
            "<li><b>AGENT</b> filters, styles and brings in data from a sentence, with your own API key or a "
            "local Ollama model. <b>How FilterMate works</b>, in its menu, tells each section again.</li>"
            "</ul>"
        ))
        text.setWordWrap(True)
        layout.addWidget(text)

        def ask_setup():
            self._setup_asked = True
            dlg.accept()

        bottom = QHBoxLayout()
        if self._agent_section_on():  # the setup is asked in the thread of AGENT: no button without the section
            setup_btn = QPushButton(self.tr("Set up FilterMate"))
            setup_btn.setDefault(True)
            setup_btn.clicked.connect(ask_setup)
            bottom.addWidget(setup_btn)
        guide_btn = QPushButton(self.tr("Open the user guide"))
        guide_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(guide_url)))
        bottom.addWidget(guide_btn)
        bottom.addStretch()
        close_btn = QPushButton(self.tr("Close"))
        close_btn.clicked.connect(dlg.accept)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

        dlg.exec()
        return True

    def get_public_api(self):
        """Get the public API instance for inter-plugin communication.

        Returns a singleton FilterMatePublicAPI that external plugins
        (e.g., Narractive) can use to apply/clear filters and subscribe
        to filter change signals.

        Returns:
            FilterMatePublicAPI: The public API adapter instance.

        Example from another plugin:
            from qgis.utils import plugins
            fm = plugins.get('filter_mate')
            if fm:
                api = fm.get_public_api()
                api.apply_filter('communes', 'population > 10000', 'narractive')
        """
        if not hasattr(self, '_public_api') or self._public_api is None:
            from .adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
            self._public_api = FilterMatePublicAPI(self)
        return self._public_api

    def run(self):
        """Run method that loads and starts the plugin"""

        if not self.pluginIsActive:
            self.pluginIsActive = True

            # print "** STARTING FilterMate"

            try:
                # dockwidget may not exist if:
                #    first run of plugin
                #    removed on close (see self.onClosePlugin method)
                if not self.app:
                    # Create app WITHOUT calling run() automatically
                    self.app = FilterMateApp(self.plugin_dir)
                    # NOW call run() after QGIS is stable and user clicked the button
                    self.app.run()
                    if self.app.dockwidget:
                        self.app.dockwidget.closingPlugin.connect(self.onClosePlugin)
                        # One dialog at the first opening of a session of QGIS, none at the very first one: what
                        # is new is for an update, and the Discord invitation waits for a later session.
                        if not self._first_opening() and not self._show_whats_new():
                            self._show_discord_welcome()
                        self._init_extensions_dockwidget_ui()
                        self.app.dockwidget.install_agent_panel(self)
                        # The AGENT section opens on its welcome, which has the link of the setup: no card offers
                        # it in front any more (2026-12-23). Asked in the dialog of what is new, it starts here;
                        # from an entry of the menu, that entry starts it, once (setup_with_agent).
                        if getattr(self, '_setup_asked', False) and not getattr(self, '_from_menu', False):
                            self.setup_with_agent()
                else:
                    # App already exists, call run() which will show the dockwidget
                    # and refresh layers if needed
                    self.app.run()
                    # Reconnect closingPlugin signal only if not already connected
                    # Use try/except to safely disconnect then reconnect
                    if self.app.dockwidget:
                        try:
                            self.app.dockwidget.closingPlugin.disconnect(self.onClosePlugin)
                        except TypeError:
                            pass  # Not connected, ignore
                        self.app.dockwidget.closingPlugin.connect(self.onClosePlugin)
                        self.app.dockwidget.install_agent_panel(self)
            except Exception as e:
                self.iface.messageBar().pushCritical(
                    "FilterMate",
                    self.tr("Error loading plugin: {0}. Check QGIS Python console for details.").format(str(e))
                )
                import traceback
                logger.error(f"Error loading plugin: {traceback.format_exc()}")
                self.pluginIsActive = False
