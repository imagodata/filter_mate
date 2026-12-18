"""
Layer Management Task

Extracted from appTasks.py during Phase 3b (Dec 2025).

This module contains the LayersManagementEngineTask class which handles:
- Adding and removing layers from FilterMate project tracking
- Managing layer properties and variables in Spatialite database
- Creating spatial indexes for layers
- Detecting and migrating legacy layer metadata
- Saving/removing layer styles

Dependencies:
- QgsTask for asynchronous execution
- Spatialite database for persistent layer properties
- QGIS layer variables for runtime property access
"""

from qgis.core import (
    Qgis,
    QgsFeatureRequest,
    QgsFeatureSource,
    QgsTask,
    QgsVectorLayer
)
from qgis.PyQt.QtCore import pyqtSignal, QTimer
from qgis.utils import iface
from qgis import processing
import logging
import os
import json
import sqlite3
import time
import uuid
from collections import OrderedDict
import re

# Import logging configuration
from ...infrastructure.logging import setup_logger, safe_log
from ...config.config import ENV_VARS

# Setup logger
logger = setup_logger(
    'FilterMate.LayerManagementTask',
    os.path.join(ENV_VARS.get("PATH_ABSOLUTE_PROJECT", "."), 'logs', 'filtermate_tasks.log'),
    level=logging.INFO
)

# The id of a row of fm_project_layers_properties written with its value as is (2026-11-24); the rows this task
# wrote before have their quotes doubled
ROW_AS_IS = "v2-"

# Import constants
# Constants - previously from modules.constants
PROVIDER_POSTGRES = "postgres"
PROVIDER_SPATIALITE = "spatialite"
PROVIDER_OGR = "ogr"

# Import utilities (migrated from modules.appUtils)
from ...infrastructure.utils import (
    get_datasource_connexion_from_layer,
    detect_layer_provider_type,
    get_best_display_field
)
from ...infrastructure.database.sql_utils import sanitize_sql_identifier

# Additional utilities from infrastructure
try:
    from ...infrastructure.utils import (
        get_source_table_name,
        geometry_type_to_string,
    )

    def escape_json_string(s):
        return s.replace('\\', '\\\\').replace('"', '\\"')
except ImportError:
    # Fallback definitions
    def get_source_table_name(layer):
        try:
            return source_of(layer).split('table=')[1].split(' ')[0].strip('"')
        except (IndexError, AttributeError, TypeError):
            return name_of(layer)  # Fallback to layer name

    def geometry_type_to_string(geom_type):
        return str(geom_type)

    def escape_json_string(s):
        return s.replace('\\', '\\\\').replace('"', '\\"')

# Import object safety utilities (migrated from modules.object_safety)
from ...infrastructure.utils import (
    safe_emit,
    safe_set_layer_variables_batch,
    is_qgis_alive,
    is_sip_deleted,
)

# Import sip for direct C++ object deletion check (v2.3.11 - crash fix)
try:
    import sip
except ImportError:
    try:
        from PyQt6 import sip
    except ImportError:
        sip = None

# Import task utilities
from ...infrastructure.database.spatialite_support import (
    safe_spatialite_connect,
    sqlite_execute_with_retry,
    ensure_db_directory_exists,
    MESSAGE_TASKS_CATEGORIES
)

# Import type utilities
from ...infrastructure.utils.type_utils import can_cast, return_typed_value

# Centralized psycopg2 availability (v2.8.6 refactoring)
from ...infrastructure.database.postgresql_support import psycopg2, PSYCOPG2_AVAILABLE, POSTGRESQL_AVAILABLE

# Import connection pool for optimized PostgreSQL operations
try:
    from ...infrastructure.database.connection_pool import (
        get_pool,
        register_pool,
        get_pool_manager,
        pooled_connection_from_layer,
        get_pooled_connection_from_layer,
        release_pooled_connection,
    )
    CONNECTION_POOL_AVAILABLE = True
except ImportError:
    CONNECTION_POOL_AVAILABLE = False
    get_pool_manager = None
    pooled_connection_from_layer = None
    get_pooled_connection_from_layer = None
    release_pooled_connection = None
    get_pool = None
    register_pool = None

# BatchMetadataLoader is optional advanced feature
BatchMetadataLoader = None

# Point cloud registration (feature-flagged, QGIS >= 3.26). Both modules are
# optional: without them the task behaves exactly as before (vector only).
try:
    from ...adapters.qgis.point_cloud_capability import get_filterable_layer_types, is_point_cloud_layer
    from ...filtermate_core.domain.point_cloud_support import build_point_cloud_layer_properties, ensure_point_cloud_layer_properties
except ImportError:
    def get_filterable_layer_types():
        """Vector layers only when the point cloud capability is unavailable."""
        return (QgsVectorLayer,)

    def is_point_cloud_layer(layer):
        """No point cloud support without the capability module."""
        return False

    def build_point_cloud_layer_properties(layer_id, layer_name, crs_authid, qgis_provider, default_is_linking=False):
        """No point cloud template without the domain module."""
        return {}

    def ensure_point_cloud_layer_properties(layer_props, template):
        """Nothing to complete without the domain module."""
        return False

# Raster registration (FilterMate 5, feature-flagged). Same contract as the
# point cloud block above: absent modules mean "no raster layer registered".
try:
    from ...adapters.qgis.point_cloud_capability import is_raster_layer
    from ...filtermate_core.domain.raster_support import build_raster_layer_properties, ensure_raster_layer_properties
except ImportError:
    def is_raster_layer(layer):
        """No raster support without the capability module."""
        return False

    def build_raster_layer_properties(layer_id, layer_name, crs_authid, qgis_provider, default_is_linking=False):
        """No raster template without the domain module."""
        return {}

    def ensure_raster_layer_properties(layer_props, template):
        """Nothing to complete without the domain module."""
        return False

try:
    from ...filtermate_core.domain.layer_facts import id_of, name_of, provider_key_of, source_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import id_of, name_of, provider_key_of, source_of


class LayersManagementEngineTask(QgsTask):
    """
    QgsTask for managing layer tracking, properties, and spatial indexes.

    This task handles the asynchronous addition and removal of layers from
    FilterMate's tracking system, including:

    - Detecting layer metadata (provider type, geometry field, primary key)
    - Storing layer properties in Spatialite database
    - Setting QGIS layer variables for runtime access
    - Creating spatial indexes (PostgreSQL GIST, QGIS spatial index)
    - Migrating legacy property formats
    - Saving/removing layer styles

    Signals:
        resultingLayers (dict): Emitted on completion with updated project layers
        savingLayerVariable (QgsVectorLayer, str, object, type): Emitted when saving a variable
        removingLayerVariable (QgsVectorLayer, str): Emitted when removing a variable
    """

    resultingLayers = pyqtSignal(dict)
    savingLayerVariable = pyqtSignal(QgsVectorLayer, str, object, type)
    removingLayerVariable = pyqtSignal(QgsVectorLayer, str)

    def __init__(self, description, task_action, task_parameters):
        """
        Initialize layer management task.

        Args:
            description (str): Task description for UI
            task_action (str): Action to perform ('add_layers', 'remove_layers')
            task_parameters (dict): Task configuration with keys:
                - task['config_data']: Configuration data
                - task['db_file_path']: Path to Spatialite database
                - task['project_uuid']: Project UUID
                - task['layers']: List of layers to process
                - task['project_layers']: Current project layers dict
                - task['reset_all_layers_variables_flag']: Whether to reset all variables
        """
        QgsTask.__init__(self, description, QgsTask.Flag.CanCancel)

        self.exception = None
        self.task_action = task_action
        self.task_parameters = task_parameters
        self.CONFIG_DATA = None
        self.db_file_path = None
        self.project_uuid = None

        self.layers = None
        self.project_layers = None
        # CONFIG_DATA["CURRENT_PROJECT"]["OPTIONS"]["LAYERS"]["LAYER_PROPERTIES_COUNT"] as this
        # task sees it (_properties_count): the worker wrote the app's configuration, finished()
        # now writes it back on the main thread (2026-10-17).
        self._layer_properties_count = None
        # Ids this task registered (add_layers) or unregistered (remove_layers): the completion
        # merges them into the current PROJECT_LAYERS, which may have changed meanwhile.
        self.changed_layer_ids = []
        # What manage_project_layers did with each layer it was given (names), for the log: see _layers_report.
        self._layers_done = self._new_layers_done()
        self.layer_properties = None
        self.layer_all_properties_flag = False
        self.outputs = {}
        self.message = None

        # PERFORMANCE: Cache PostgreSQL connection availability per datasource URI
        # This avoids opening/closing connections for each layer during init
        self._postgresql_connection_cache = {}

        # THREAD SAFETY (v2.3.10): Queue for layer variable operations
        # QgsExpressionContextUtils calls must happen in main thread (finished() method)
        # This queue stores: (layer_id, variable_key, value) tuples for setLayerVariable
        # or (layer_id, None, None) for setLayerVariables({}) to clear all
        self._deferred_layer_variables = []

        # THREAD SAFETY: Store warnings for display in finished() on main thread
        # DO NOT call iface.messageBar() from run() - causes crash (access violation)
        self._deferred_warnings = []

        # JSON templates for layer properties
        # NOTE: has_combine_operator defaults to false - additive filter is auto-enabled
        # when existing subsets are detected on source or distant layers (see _synchronize_layer_widgets)
        # source_layer_combine_operator and other_layers_combine_operator default to "AND" (index 0)
        self.json_template_layer_infos = (
            '{"layer_geometry_type":"%s","layer_name":"%s","layer_table_name":"%s","layer_id":"%s",'
            '"layer_schema":"%s","is_already_subset":false,"layer_provider_type":"%s","layer_crs_authid":"%s",'
            '"primary_key_name":"%s","primary_key_idx":%s,"primary_key_type":"%s",'
            '"layer_geometry_field":"%s","primary_key_is_numeric":%s,"is_current_layer":false }'
        )
        self.json_template_layer_exploring = (
            '{"is_changing_all_layer_properties":true,"is_tracking":false,"is_selecting":false,'
            '"is_linking":false,"current_exploring_groupbox":"single_selection",'
            '"single_selection_expression":"%s","multiple_selection_expression":"%s",'
            '"custom_selection_expression":"%s" }'
        )
        self.json_template_layer_filtering = (
            '{"has_layers_to_filter":false,"layers_to_filter":[],"has_combine_operator":false,'
            '"source_layer_combine_operator":"AND","other_layers_combine_operator":"AND",'
            '"has_geometric_predicates":false,"geometric_predicates":[],'
            '"use_centroids_source_layer":false,"use_centroids_distant_layers":false,'
            '"has_buffer_value":false,"buffer_value":0.0,"buffer_value_property":false,'
            '"buffer_value_expression":"","has_buffer_type":false,"buffer_type":"Round",'
            '"buffer_segments":5,"has_simplify_tolerance":false,"simplify_tolerance":0.0 }'
        )

        global ENV_VARS
        self.PROJECT = ENV_VARS["PROJECT"]
        # The Processing settings for the worker's contexts, read here on the main thread (2026-10-17)
        try:
            from ...infrastructure.utils.processing_context import capture_processing_settings
            capture_processing_settings()
        except ImportError:  # test doubles of the plugin packages
            pass
        # The provider, the source, the id and the name of the layers, read here on the main thread
        # (2026-11-20): the worker asks them to core.domain.layer_facts, not to the layers
        self._layer_facts = None
        try:
            from ...infrastructure.utils.layer_facts import capture_layer_facts
            self._layer_facts = capture_layer_facts((task_parameters.get("task") or {}).get("layers") or ())
        except Exception:  # nosec B110 - the worker then reads the layers themselves, as before
            pass
        # The settings the project carries for the layers to register, read here on the main thread (2026-11-24):
        # once saved, the project is the truth for them, the SQLite of this computer a working copy
        # (a fresh reload starts from the defaults: then nothing is read). The project is the truth only for values
        # this version wrote, in a project that can be saved (project_is_truth); else this computer's SQLite wins.
        self._project_settings = {}
        # {layer_id: {group: {key: (this computer's value, the project's)}}}: the settings of the project that differ
        # from this computer's, asked to the user when the task ends (FilterMateApp, LayerSettingsQuestion)
        self.settings_to_ask = {}
        self._project_settings_win = set()  # ids of the layers whose settings this version wrote (layer_is_truth)
        self._project_layer_ids = None
        self._queued_at = None  # a variable the panel writes from now on wins over what this task queues
        task = task_parameters.get("task") or {}
        if task_action == 'add_layers' and not task.get("reset_all_layers_variables_flag"):
            try:
                from ...infrastructure.utils import layer_settings
                layers = task.get("layers") or ()
                self._queued_at = layer_settings.write_epoch()
                self._project_settings = layer_settings.capture_layer_settings(layers, task.get("project_layers") or {})
                self._project_settings_win = layer_settings.truth_layer_ids(layers)
                self._project_layer_ids = layer_settings.project_layer_ids()
            except Exception as exc:  # catch-all safety net: the SQLite of this computer then gives them, as before
                logger.warning(f"Settings of the project not read for the layers to register: {exc}")

    def _ensure_db_directory_exists(self):
        """
        Ensure the database directory exists before connecting.

        Delegates to the centralized ensure_db_directory_exists function
        in task_utils.py for consistent behavior across all tasks.

        Raises:
            OSError: If directory cannot be created
            ValueError: If db_file_path is invalid
        """
        ensure_db_directory_exists(self.db_file_path)

    def _safe_spatialite_connect(self):
        """
        Safely connect to Spatialite database, ensuring directory exists.

        Delegates to centralized safe_spatialite_connect() in task_utils.py.

        Returns:
            sqlite3.Connection: Database connection

        Raises:
            OSError: If directory cannot be created
            sqlite3.OperationalError: If database cannot be opened
        """
        return safe_spatialite_connect(self.db_file_path)

    def run(self):
        """
        Execute the layer management task.

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            result = False

            self.CONFIG_DATA = self.task_parameters["task"]["config_data"]
            self.db_file_path = self.task_parameters["task"]["db_file_path"]
            self.project_uuid = self.task_parameters["task"]["project_uuid"]

            logger.info(f"LayersManagementEngineTask.run() started: action={self.task_action}, db_path={self.db_file_path}")
            self._perf_run_started = time.perf_counter()

            if self.task_action == 'add_layers':
                self.layers = self.task_parameters["task"]["layers"]
                # A copy (2026-10-17), as for remove_layers: this worker added the new layers to the
                # app's PROJECT_LAYERS while the main thread read it. The completion merges the
                # registered ids into the current dict (LayerTaskCompletionHandler._merge_task_result).
                self.project_layers = dict(self.task_parameters["task"]["project_layers"])
                self.reset_all = self.task_parameters["task"]["reset_all_layers_variables_flag"]

                logger.info(f"add_layers task: processing {len(self.layers)} layers, current project_layers count: {len(self.project_layers)}")

                # Verify database is accessible before processing
                try:
                    with self._safe_spatialite_connect():
                        pass  # Connection test - context manager handles close
                    logger.debug("Database accessibility check: OK")
                except (OSError, RuntimeError) as db_err:
                    logger.error(f"Database accessibility check FAILED: {db_err}", exc_info=True)
                    raise

                result = self.manage_project_layers()
                if self.isCanceled() or result is False:
                    return False

            elif self.task_action == 'remove_layers':
                self.layers = self.task_parameters["task"]["layers"]
                # A copy: deleting from the shared PROJECT_LAYERS in this worker thread hid the removal
                # from LayerTaskCompletionHandler._handle_remove_layers (it compares the dock's dict with
                # the result to delete the layer's properties and history), and the UI may iterate it.
                self.project_layers = dict(self.task_parameters["task"]["project_layers"])
                self.reset_all = self.task_parameters["task"]["reset_all_layers_variables_flag"]
                result = self.manage_project_layers()
                if self.isCanceled() or result is False:
                    return False

            return True

        except Exception as e:  # catch-all safety net: QgsTask.run() must not propagate exceptions
            self.exception = e
            # Provide detailed error information for database issues
            error_msg = f'LayerManagementEngineTask run() failed: {e}'
            if 'unable to open database file' in str(e):
                error_msg += f'\nDatabase path: {self.db_file_path}'
                if self.db_file_path:
                    db_dir = os.path.dirname(self.db_file_path)
                    error_msg += f'\nDatabase directory: {db_dir}'
                    error_msg += f'\nDirectory exists: {os.path.exists(db_dir) if db_dir else "N/A"}'
            safe_log(logger, logging.ERROR, error_msg, exc_info=True)
            return False

    def _config_layers_options(self):
        """CONFIG_DATA["CURRENT_PROJECT"]["OPTIONS"]["LAYERS"], {} when absent."""
        try:
            return self.CONFIG_DATA["CURRENT_PROJECT"]["OPTIONS"]["LAYERS"]
        except (KeyError, TypeError):
            return {}

    def _properties_count(self):
        """LAYER_PROPERTIES_COUNT for this task: read once from CONFIG_DATA, then the task's own."""
        if getattr(self, '_layer_properties_count', None) is None:
            self._layer_properties_count = self._config_layers_options().get("LAYER_PROPERTIES_COUNT", 0)
        return self._layer_properties_count

    @staticmethod
    def _new_layers_done():
        return {'registered': [], 'known': [], 'other_type': [], 'dropped': [], 'removed': [], 'unknown': []}

    @staticmethod
    def _layer_label(layer):
        """A layer's name for the log (an id string stands for itself)."""
        try:
            return layer if isinstance(layer, str) else name_of(layer)
        except (AttributeError, RuntimeError):
            return '?'

    def _layers_report(self):
        """What the task did, for the log: layers received against layers registered or removed, and what was left
        aside (not a filterable type, no geometry, not registered). Names are listed for the layers left aside."""
        done = getattr(self, '_layers_done', None) or self._new_layers_done()
        received = len(self.layers or [])

        def named(key):
            names = done[key]
            shown = ', '.join(repr(name) for name in names[:5])
            return f"{len(names)} ({shown}{', ...' if len(names) > 5 else ''})"

        if self.task_action == 'remove_layers':
            text = f"{len(done['removed'])} of {received} layer(s) removed"
            if done['unknown']:
                text += f", {len(done['unknown'])} not registered"
            return text
        text = f"{len(done['registered'])} of {received} layer(s) registered"
        for key, why in (('known', 'already registered'), ('other_type', 'not a filterable type'),
                         ('dropped', 'left out (no geometry, or its properties could not be built)')):
            if done[key]:
                text += f"; {why}: {named(key) if key != 'known' else len(done[key])}"
        return text

    def manage_project_layers(self):
        """
        Manage addition/removal of layers to/from project tracking.

        Returns:
            bool: True if successful, False otherwise
        """
        result = False

        if self.reset_all is True:
            result = self.remove_variables_from_all_layers()
            if self.isCanceled() or result is False:
                return False

        filterable_types = get_filterable_layer_types() or (QgsVectorLayer,)
        total = len(self.layers)
        self._layers_done = done = self._new_layers_done()
        for i, layer in enumerate(self.layers):
            if self.isCanceled():
                return False
            if total > 0:
                self.setProgress((i / total) * 100)
            if self.task_action == 'add_layers':
                layer_id = None
                label = self._layer_label(layer)
                try:
                    if not isinstance(layer, filterable_types):
                        done['other_type'].append(label)
                    else:
                        layer_id = id_of(layer)
                        if layer_id in self.project_layers:
                            done['known'].append(label)
                        else:
                            result = self.add_project_layer(layer)
                            if id_of(layer) in self.project_layers:
                                self.changed_layer_ids.append(layer_id)
                                done['registered'].append(label)
                            else:
                                done['dropped'].append(label)
                except RuntimeError:
                    # The project can remove a C++ layer between any two reads, including
                    # the last id_of() in add_project_layer. A genuine error on a live
                    # layer must still reach run() and its normal error reporting.
                    if not is_sip_deleted(layer):
                        raise
                    if layer_id is not None:
                        self.project_layers.pop(layer_id, None)
                        self.changed_layer_ids[:] = [key for key in self.changed_layer_ids if key != layer_id]
                        self._deferred_layer_variables[:] = [entry for entry in self._deferred_layer_variables
                                                            if entry[0] != layer_id]
                        (getattr(self, 'settings_to_ask', None) or {}).pop(layer_id, None)
                    done['dropped'].append(label)
                    logger.info("Layer removed during registration, left out: %s", label)
                # add_project_layer may return False for a non-spatial layer; the
                # other layers still need registering unless QGIS canceled this task.
                if self.isCanceled():
                    return False
            elif self.task_action == 'remove_layers':
                # Ids (QGIS layersWillBeRemoved) or layer objects of any type (a raster / point cloud
                # kind switched off: no longer a filterable type). Until 5.0 no id ever matched the
                # isinstance check, so removed layers stayed registered with their properties.
                layer_id = layer if isinstance(layer, str) else (id_of(layer) if hasattr(layer, 'id') else None)
                if layer_id is not None:
                    # Even when absent from this task's copy: an add_layers running meanwhile may
                    # register it, and the layer is leaving the project (or its kind turned off).
                    self.changed_layer_ids.append(layer_id)
                if layer_id in self.project_layers:
                    result = self.remove_project_layer(layer_id)
                    if self.isCanceled() or result is False:
                        return False
                    done['removed'].append(self._layer_label(layer))
                else:
                    done['unknown'].append(self._layer_label(layer))

        # Sort layers once after all operations (performance optimization)
        self.project_layers = dict(OrderedDict(sorted(
            self.project_layers.items(),
            key=lambda layer: (
                layer[1]['infos'].get('layer_geometry_type', 'Unknown'),
                layer[1]['infos'].get('layer_name', '')
            )
        )))

        logger.info(f"manage_project_layers completed successfully: {self._layers_report()}; "
                    f"{len(self.project_layers)} layers in project_layers")
        return True

    def _load_existing_layer_properties(self, layer):
        """
        Load existing layer properties from Spatialite database.

        Args:
            layer (QgsVectorLayer): Layer to load properties for

        Returns:
            dict: Dictionary with 'infos', 'exploring', 'filtering' keys, or empty dict if not found
        """
        spatialite_results = self.select_properties_from_spatialite(id_of(layer))
        expected_count = self._properties_count()

        if not spatialite_results:
            return {}

        existing_layer_variables = {
            "infos": {},
            "exploring": {},
            "filtering": {}
        }

        for property in spatialite_results:
            if property[0] in existing_layer_variables:
                # Written as is from 2026-11-24 (an id "v2-..."); before, this task doubled the quotes and the panel
                # did not, so a value of the panel such as "x" <> '' came back as "x" <> '
                text = property[2] if len(property) > 3 and str(property[3]).startswith(ROW_AS_IS) \
                    else property[2].replace("\'\'", "\'")
                value_typped, type_returned = self.return_typped_value(text, 'load')
                if property[0] != "infos":
                    # 2026-11-24: a flag this task stored as a bool (SQLite keeps 1 for it): a bool again, before
                    # it goes into the project and to the panel (Qt6 takes no int for setChecked)
                    from ..domain.project_layer_settings import as_flag
                    value_typped = as_flag(property[1], value_typped)
                existing_layer_variables[property[0]][property[1]] = value_typped

                # THREAD SAFETY (v2.3.10): Queue for main thread execution. A list as its JSON text, as the panel
                # writes it (2026-11-24: an empty list stored as such comes back from a .qgz as None)
                variable_key = f"filterMate_{property[0]}_{property[1]}"
                stored = json.dumps(value_typped) if isinstance(value_typped, (list, dict)) else value_typped
                self._deferred_layer_variables.append((id_of(layer), variable_key, stored))

        # If property count has changed, update it
        actual_count = (
            len(existing_layer_variables.get("infos", {})) +
            len(existing_layer_variables.get("exploring", {})) +
            len(existing_layer_variables.get("filtering", {}))
        )
        if actual_count > 0 and actual_count != expected_count:
            logger.debug(f"Property count changed from {expected_count} to {actual_count} for layer {id_of(layer)}")
            self._layer_properties_count = actual_count

        return existing_layer_variables

    def _apply_project_settings(self, layer, layer_variables, local=None):
        """Put the settings the project carries for ``layer`` over the ones of this computer (2026-11-24).

        Once saved, the project is the truth for the ``exploring`` and ``filtering`` settings of its layers: opened on
        another computer, or moved, the SQLite here has none of them, or older ones. They were read on the main thread
        when the task was created (``capture_layer_settings``). Each is queued again as stored, after the value of
        the SQLite or the default, so a variable already right is not written.

        When the project is not the truth (written by an earlier version, read-only, no file: ``project_is_truth``),
        a setting this computer's SQLite has stays, and is written into the project.

        A setting of the project that differs from the one of this computer's SQLite is not applied here
        (2026-11-24): the user is asked once for the whole project which groups to take (``settings_to_ask``, read by
        the app when the task ends). Until then the panel holds this computer's value and the project keeps its own.

        Args:
            layer (QgsVectorLayer): Layer being registered
            layer_variables (dict): Its properties ('infos', 'exploring', 'filtering'), completed in place
            local (dict): What the SQLite gave for the layer, None for a layer this computer never saw
        """
        settings = (getattr(self, '_project_settings', None) or {}).get(id_of(layer))
        if not settings:
            return
        from ..domain.project_layer_settings import empty_value, same_setting, storable, typed_value, variable_name

        def load(text):
            return self.return_typped_value(text, 'load')[0]

        winners = getattr(self, '_project_settings_win', None)
        project_wins = winners if isinstance(winners, bool) else (winners is None or id_of(layer) in winners)
        applied = 0
        for group, values in settings.items():
            target = layer_variables.setdefault(group, {})
            for key, stored in values.items():
                if not project_wins and local and key in local.get(group, {}):
                    continue
                if stored is None:  # an empty text, or an empty list stored as such, read from a .qgz
                    stored = storable(empty_value(target.get(key), key))
                self._deferred_layer_variables.append((id_of(layer), variable_name(group, key), storable(stored)))
                value = typed_value(stored, load)
                mine = (local or {}).get(group, {})
                if key in mine and not same_setting(mine[key], value, load, key):
                    # Asked to the user once the task ends: this computer's value until the answer
                    asks = getattr(self, 'settings_to_ask', None)
                    if asks is None:
                        asks = self.settings_to_ask = {}
                    asks.setdefault(id_of(layer), {}).setdefault(group, {})[key] = (mine[key], value)
                    continue
                target[key] = value
                applied += 1
        logger.debug(f"Layer {id_of(layer)}: {applied} setting(s) of the project applied")

    def _drop_missing_layers(self, layer_props):
        """The panel works only with the layers of the project (2026-11-24): a layer duplicated, or added from a .qlr,
        brings the layers to filter of its source. In memory only: the SQLite and the project keep what they hold, as
        the list of layers may be read before every layer of a long opening is there."""
        layer_ids = getattr(self, '_project_layer_ids', None)
        if layer_ids is None:
            return
        from ..domain.project_layer_settings import LAYER_ID_LISTS, present_layers, same_setting
        filtering = layer_props.get("filtering", {})
        for key in LAYER_ID_LISTS:
            if key in filtering:
                filtering[key] = present_layers(filtering[key], layer_ids)
        # A difference asked about is compared as the panel holds it, with the same layers left out; it is kept as
        # stored (a layer not loaded yet when the task was made must not leave the project)
        asked = (getattr(self, 'settings_to_ask', None) or {}).get(layer_props.get("infos", {}).get("layer_id"), {})
        for key in LAYER_ID_LISTS:
            pair = asked.get("filtering", {}).get(key)
            if pair is None:
                continue
            mine, theirs = present_layers(pair[0], layer_ids), present_layers(pair[1], layer_ids)
            if same_setting(mine, theirs, lambda text: self.return_typped_value(text, 'load')[0], key):
                del asked["filtering"][key]

    @staticmethod
    def _provider_geometry_column(layer):
        """The geometry column as the provider names it (QGIS 3.42 and later), "" when it does not say."""
        try:
            name = getattr(layer.dataProvider(), "geometryColumnName", str)()
            return name if isinstance(name, str) else ""
        except (RuntimeError, AttributeError, TypeError):
            return ""

    def _persist_verified_geometry_field(self, infos, layer):
        """Replace a stored geometry column that no longer matches the layer URI.

        2026-09-14: a dozen PostgreSQL layers carried ``layer_geometry_field =
        'geom'`` (written by an older version) while their URI says
        ``geometrie``. LayerOrganizer corrected the value in memory at every
        task and logged "Geometry column mismatch" each time, but nothing wrote
        it back. The stored value is fixed here, once, in the layer variables
        (deferred to the main thread) and in the FilterMate database.
        """
        try:
            if provider_key_of(layer) == 'ogr':  # a GeoPackage written without its column (2026-12-17)
                detected = self._provider_geometry_column(layer)
            elif provider_key_of(layer) not in ('postgres', 'spatialite'):
                return
            else:
                from qgis.core import QgsDataSourceUri
                detected = QgsDataSourceUri(source_of(layer)).geometryColumn()
        except (RuntimeError, AttributeError, TypeError):
            return
        stored = infos.get("layer_geometry_field")
        if not detected or not stored or stored in ('NULL', 'None') or stored == detected:
            return
        logger.info(
            f"Geometry column of layer {name_of(layer)} corrected once: stored='{stored}', actual='{detected}'"
        )
        infos["layer_geometry_field"] = detected
        self._deferred_layer_variables.append((id_of(layer), "filterMate_infos_layer_geometry_field", detected))
        try:
            with self._safe_spatialite_connect() as conn:
                cur = conn.cursor()
                cur.execute(
                    """UPDATE fm_project_layers_properties
                       SET meta_value = ?, _updated_at = datetime()
                       WHERE fk_project = ? AND layer_id = ?
                       AND meta_type = 'infos' AND meta_key = 'layer_geometry_field'""",
                    (detected, str(self.project_uuid), id_of(layer))
                )
                conn.commit()
                cur.close()
        except (OSError, RuntimeError) as e:
            logger.warning(f"Could not persist the geometry column of {name_of(layer)}: {e}")

    def _migrate_legacy_geometry_field(self, layer_variables, layer):
        """
        Migrate legacy properties and ensure all required properties exist.

        This function handles backward compatibility for layers created with older versions
        of the plugin. It ensures that:
        1. Old property names are migrated to new names
        2. All required properties exist with sensible defaults
        3. Expression properties use the layer's primary key

        Args:
            layer_variables (dict): Dictionary with layer properties
            layer (QgsVectorLayer): Layer being processed
        """
        infos = layer_variables.get("infos", {})
        exploring = layer_variables.get("exploring", {})
        primary_key = infos.get("primary_key_name", "id")

        # Migrate old geometry_field to layer_geometry_field
        if "geometry_field" in infos and "layer_geometry_field" not in infos:
            infos["layer_geometry_field"] = infos["geometry_field"]
            del infos["geometry_field"]
            logger.info(f"Migrated geometry_field to layer_geometry_field for layer {id_of(layer)}")

        self._persist_verified_geometry_field(infos, layer)

        # Ensure all required exploring boolean flags exist
        exploring_booleans = {
            "is_linking": self._get_default_is_linking(),
            "is_selecting": False,
            "is_tracking": False,
            "is_changing_all_layer_properties": True
        }
        for prop_name, default_value in exploring_booleans.items():
            if prop_name not in exploring:
                exploring[prop_name] = default_value
                logger.info(f"Added missing '{prop_name}' property for layer {id_of(layer)}")

        # Ensure exploring groupbox property exists
        if "current_exploring_groupbox" not in exploring:
            exploring["current_exploring_groupbox"] = "single_selection"
            logger.info(f"Added missing 'current_exploring_groupbox' property for layer {id_of(layer)}")

        # Ensure all expression properties exist with primary key as default
        # FIX v4.1 Simon 2026-01-16: Garantir un fallback robuste si primary_key est vide
        expression_properties = [
            "single_selection_expression",
            "multiple_selection_expression",
            "custom_selection_expression"
        ]

        # Déterminer le fallback field à utiliser
        fallback_field = None
        if primary_key:
            fallback_field = str(primary_key)
        else:
            # Essayer d'obtenir le premier champ du layer
            try:
                fields = layer.fields()
                if fields.count() > 0:
                    fallback_field = fields[0].name()
                    logger.info(f"No primary key, using first field '{fallback_field}' for layer {id_of(layer)}")
                else:
                    fallback_field = "$id"
                    logger.warning(f"Layer {id_of(layer)} has no fields, using $id as fallback")
            except (RuntimeError, AttributeError) as e:
                fallback_field = "$id"
                logger.error(f"Error getting fields for layer {id_of(layer)}: {e}, using $id")

        for prop_name in expression_properties:
            if prop_name not in exploring:
                exploring[prop_name] = fallback_field
                logger.info(f"Added missing '{prop_name}' = '{fallback_field}' for layer {id_of(layer)}")

            # Update database with new key name
            try:
                with self._safe_spatialite_connect() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        """UPDATE fm_project_layers_properties
                           SET meta_key = 'layer_geometry_field'
                           WHERE fk_project = ? AND layer_id = ?
                           AND meta_type = 'infos' AND meta_key = 'geometry_field'""",
                        (str(self.project_uuid), id_of(layer))
                    )
                    conn.commit()
                    cur.close()
                logger.debug(f"Updated database for layer {id_of(layer)}")
            except (OSError, RuntimeError) as e:
                logger.warning(f"Could not update database for migration: {e}")

        # Add layer_table_name if missing
        if "layer_table_name" not in infos:
            source_table_name = get_source_table_name(layer)
            infos["layer_table_name"] = source_table_name
            logger.info(f"Added layer_table_name='{source_table_name}' for layer {id_of(layer)}")

            try:
                with self._safe_spatialite_connect() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        # 2026-11-24: with the id and the date (NOT NULL): without them the row was refused
                        # (sqlite3.IntegrityError) and the registration of the layer failed
                        """INSERT INTO fm_project_layers_properties
                           (id, _updated_at, fk_project, layer_id, meta_type, meta_key, meta_value)
                           VALUES (?, datetime(), ?, ?, 'infos', 'layer_table_name', ?)""",
                        (f"{ROW_AS_IS}{uuid.uuid4()}", str(self.project_uuid), id_of(layer), source_table_name)
                    )
                    conn.commit()
                    cur.close()
            except (OSError, RuntimeError, sqlite3.Error) as e:
                logger.warning(f"Could not add layer_table_name to database: {e}")

        # Add layer_provider_type if missing
        if "layer_provider_type" not in infos:
            layer_provider_type = detect_layer_provider_type(layer)
            infos["layer_provider_type"] = layer_provider_type
            logger.debug(f"Added layer_provider_type='{layer_provider_type}' for layer {id_of(layer)}")

            try:
                with self._safe_spatialite_connect() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        # 2026-11-24: with the id and the date (NOT NULL): without them the row was refused
                        # (sqlite3.IntegrityError) and the registration of the layer failed
                        """INSERT INTO fm_project_layers_properties
                           (id, _updated_at, fk_project, layer_id, meta_type, meta_key, meta_value)
                           VALUES (?, datetime(), ?, ?, 'infos', 'layer_provider_type', ?)""",
                        (f"{ROW_AS_IS}{uuid.uuid4()}", str(self.project_uuid), id_of(layer), layer_provider_type)
                    )
                    conn.commit()
                    cur.close()
            except (OSError, RuntimeError, sqlite3.Error) as e:
                logger.warning(f"Could not add layer_provider_type to database: {e}")

            # THREAD SAFETY (v2.3.10): Queue for main thread execution
            self._deferred_layer_variables.append((id_of(layer), "filterMate_infos_layer_table_name", infos.get("layer_table_name", "")))

        # Add layer_geometry_type if missing
        if "layer_geometry_type" not in infos:
            layer_geometry_type = geometry_type_to_string(layer)
            infos["layer_geometry_type"] = layer_geometry_type
            logger.info(f"Added layer_geometry_type='{layer_geometry_type}' for layer {id_of(layer)}")

            try:
                with self._safe_spatialite_connect() as conn:
                    cur = conn.cursor()
                    cur.execute(
                        # 2026-11-24: with the id and the date (NOT NULL): without them the row was refused
                        # (sqlite3.IntegrityError) and the registration of the layer failed
                        """INSERT INTO fm_project_layers_properties
                           (id, _updated_at, fk_project, layer_id, meta_type, meta_key, meta_value)
                           VALUES (?, datetime(), ?, ?, 'infos', 'layer_geometry_type', ?)""",
                        (f"{ROW_AS_IS}{uuid.uuid4()}", str(self.project_uuid), id_of(layer), layer_geometry_type)
                    )
                    conn.commit()
                    cur.close()
            except (OSError, RuntimeError, sqlite3.Error) as e:
                logger.warning(f"Could not add layer_geometry_type to database: {e}")

    def _detect_layer_metadata(self, layer, layer_provider_type):
        """
        Detect layer-specific metadata based on provider.

        Args:
            layer (QgsVectorLayer): Layer to analyze
            layer_provider_type (str): Provider type constant

        Returns:
            tuple: (source_schema, geometry_field)
        """
        source_schema = 'NULL'
        geometry_field = 'NULL'

        if layer_provider_type == PROVIDER_POSTGRES:
            # IMPROVED: Use QgsDataSourceUri for reliable parsing instead of fragile regex
            try:
                from qgis.core import QgsDataSourceUri
                source_uri = QgsDataSourceUri(source_of(layer))

                # Extract schema
                schema = source_uri.schema()
                if schema:
                    source_schema = schema
                else:
                    # Fallback to 'public' if no schema specified
                    source_schema = 'public'

                # Extract geometry field
                geom_col = source_uri.geometryColumn()
                if geom_col:
                    geometry_field = geom_col
                else:
                    # Fallback to default
                    geometry_field = 'geom'

                logger.debug(f"PostgreSQL layer metadata: schema={source_schema}, geometry_field={geometry_field}")

            except (RuntimeError, AttributeError, ValueError) as e:
                logger.warning(f"Error parsing PostgreSQL layer source: {e}, falling back to regex")
                # Fallback to regex if QgsDataSourceUri fails
                layer_source = source_of(layer)
                regexp_match_schema = re.search(r'(?<=table=")[a-zA-Z0-9_-]*(?="\.)', layer_source)
                if regexp_match_schema:
                    source_schema = regexp_match_schema.group()
                regexp_match_geom = re.search(r'(?<=\()[a-zA-Z0-9_-]*(?=\))', layer_source)
                if regexp_match_geom:
                    geometry_field = regexp_match_geom.group()

        elif layer_provider_type in [PROVIDER_SPATIALITE, PROVIDER_OGR]:
            # FIX v2.4.13: Improved geometry column detection for GeoPackage/Spatialite
            # Try multiple methods in order of reliability
            detected_geom_field = None

            # METHOD 0: Directly ask the layer (most reliable)
            try:
                geom_col = self._provider_geometry_column(layer) or layer.geometryColumn()
                if geom_col and geom_col.strip():
                    detected_geom_field = geom_col
                    logger.debug(f"Geometry column from layer.geometryColumn(): '{detected_geom_field}'")
            except (RuntimeError, AttributeError):
                pass

            # METHOD 1: Query GeoPackage metadata (for .gpkg files)
            if not detected_geom_field:
                try:
                    source = source_of(layer)
                    source_path = source.split('|')[0] if '|' in source else source

                    if source_path.lower().endswith('.gpkg'):
                        import sqlite3
                        import os

                        if os.path.isfile(source_path):
                            # Extract table name from source
                            from qgis.core import QgsDataSourceUri
                            uri_obj = QgsDataSourceUri(layer.dataProvider().dataSourceUri())
                            table_name = uri_obj.table()

                            if not table_name:
                                # Fallback: extract from source string
                                for part in source.split('|'):
                                    if part.startswith('layername='):
                                        table_name = part.split('=')[1]
                                        break

                            conn = sqlite3.connect(source_path)
                            cursor = conn.cursor()
                            if table_name:
                                cursor.execute(
                                    "SELECT column_name FROM gpkg_geometry_columns WHERE table_name = ?",
                                    (table_name,)
                                )
                            else:
                                # 2026-12-17: a file opened without "|layername=" is its first table. Left to the
                                # default below, its spatial filter named a column it has not and kept nothing.
                                cursor.execute("SELECT column_name FROM gpkg_geometry_columns ORDER BY rowid LIMIT 1")
                            result = cursor.fetchone()
                            if result and result[0]:
                                detected_geom_field = result[0]
                                logger.debug(f"Geometry column from gpkg_geometry_columns: '{detected_geom_field}'")
                            conn.close()
                except (OSError, RuntimeError, AttributeError) as e:
                    logger.debug(f"Could not query GeoPackage metadata: {e}")

            # Final assignment with fallback
            if detected_geom_field:
                geometry_field = detected_geom_field
            else:
                # Default fallback based on common conventions
                geometry_field = 'geom' if layer_provider_type == PROVIDER_OGR else 'geometry'
                logger.debug(f"Using default geometry field: '{geometry_field}'")

        # FIX v4.0.8 (2026-01-16): FINAL FALLBACK - never return 'NULL' as geometry_field
        # This ensures all layers have a valid geometry column from initialization
        # (avoids fallback detection during filtering task)
        if geometry_field == 'NULL' or not geometry_field:
            # Try to detect from layer directly
            try:
                geom_col = layer.geometryColumn()
                if geom_col and geom_col.strip():
                    geometry_field = geom_col
                    logger.info(f"Final fallback: detected geometry column '{geometry_field}' from layer.geometryColumn()")
                else:
                    geometry_field = 'geom'  # Ultimate fallback
                    logger.info("Final fallback: using default geometry column 'geom'")
            except (RuntimeError, AttributeError):
                geometry_field = 'geom'
                logger.info("Final fallback: using default geometry column 'geom' (detection failed)")

        return source_schema, geometry_field

    def _build_new_layer_properties(self, layer, primary_key_result):
        """
        Build property dictionaries for a new layer.

        Args:
            layer (QgsVectorLayer): Layer to build properties for
            primary_key_result (tuple): Tuple from search_primary_key_from_layer

        Returns:
            dict: Dictionary with 'infos', 'exploring', 'filtering' keys
        """
        primary_key_name, primary_key_idx, primary_key_type, primary_key_is_numeric = primary_key_result

        # Detect provider type and metadata
        layer_provider_type = detect_layer_provider_type(layer)
        source_schema, geometry_field = self._detect_layer_metadata(layer, layer_provider_type)

        # Convert geometry type
        layer_geometry_type = geometry_type_to_string(layer)

        # Get actual source table name
        source_table_name = get_source_table_name(layer)

        # Check PostgreSQL connection availability for PostgreSQL layers
        # CRITICAL FIX v2.5.19: PostgreSQL layers are ALWAYS available for basic filtering
        # via QGIS native API (setSubsetString) - this works without psycopg2!
        # psycopg2 is only needed for ADVANCED features (materialized views, custom indexes)
        #
        # Two flags:
        # - postgresql_connection_available: True for all valid PostgreSQL layers (basic filtering works)
        # - psycopg2_connection_available: True only if psycopg2 can connect (for advanced features)
        postgresql_connection_available = False
        psycopg2_connection_available = False

        # v3.0.5: CRITICAL FIX - PostgreSQL layers are ALWAYS filterable via QGIS native API
        # psycopg2 is only needed for ADVANCED features (materialized views, indexes)
        # Basic filtering via setSubsetString() works without psycopg2
        if layer_provider_type == PROVIDER_POSTGRES:
            # PostgreSQL layer is valid and loaded in QGIS = basic filtering ALWAYS works
            # via setSubsetString() which uses QGIS native PostgreSQL provider
            postgresql_connection_available = True
            logger.debug(f"PostgreSQL layer {name_of(layer)}: basic filtering available via QGIS native API (psycopg2 not required)")

            # Warn user if psycopg2 is not available (advanced features disabled)
            if not POSTGRESQL_AVAILABLE:
                logger.info(
                    f"⚠️ PostgreSQL layer '{name_of(layer)}': psycopg2 not installed.\n"
                    "   Basic filtering works, but for MUCH faster performance:\n"
                    "   → Install: pip install psycopg2-binary\n"
                    "   → Enables materialized views (10-100x faster for large datasets)"
                )

            # Only test psycopg2 connection for advanced features (if psycopg2 is available)
            if POSTGRESQL_AVAILABLE and PSYCOPG2_AVAILABLE:
                try:
                    from qgis.core import QgsDataSourceUri
                    from ...infrastructure.database.pg_connect import connection_identity
                    uri = QgsDataSourceUri(source_of(layer))
                    # 2026-11-12: host:port:database was "::" for every pg_service.conf
                    # service; the identity also tells users and authentications apart
                    cache_key = connection_identity(uri, uri.param('authcfg'))

                    if cache_key in self._postgresql_connection_cache:
                        psycopg2_connection_available = self._postgresql_connection_cache[cache_key]
                        logger.debug(f"PostgreSQL connection for {name_of(layer)}: using cached psycopg2 result ({psycopg2_connection_available})")
                    else:
                        # Test connection once per datasource
                        conn, _ = get_datasource_connexion_from_layer(layer)
                        if conn is not None:
                            psycopg2_connection_available = True
                            conn.close()
                            logger.debug(f"PostgreSQL layer {name_of(layer)}: psycopg2 connection available (advanced features enabled)")
                        else:
                            logger.info(f"PostgreSQL layer {name_of(layer)}: psycopg2 connection unavailable (advanced features disabled, basic filtering still works)")
                        # Cache the result for other layers from same database
                        self._postgresql_connection_cache[cache_key] = psycopg2_connection_available
                except (RuntimeError, OSError, AttributeError) as e:
                    logger.info(f"PostgreSQL psycopg2 connection test failed for {name_of(layer)}: {e} (advanced features disabled, basic filtering still works)")
            else:
                logger.debug(f"PostgreSQL layer {name_of(layer)}: psycopg2 not installed (advanced features disabled, basic filtering still works)")

        # Build properties from JSON templates
        # CRITICAL: Escape all string values to prevent JSON parsing errors
        # with special characters like em-dash (—), quotes, backslashes
        new_layer_variables = {}
        new_layer_variables["infos"] = json.loads(
            self.json_template_layer_infos % (
                escape_json_string(layer_geometry_type),
                escape_json_string(name_of(layer)),
                escape_json_string(source_table_name) if source_table_name else "",
                escape_json_string(id_of(layer)),
                escape_json_string(source_schema) if source_schema else "",
                escape_json_string(layer_provider_type),
                escape_json_string(layer.sourceCrs().authid()),
                escape_json_string(primary_key_name) if primary_key_name else "",
                primary_key_idx,
                escape_json_string(primary_key_type) if primary_key_type else "",
                escape_json_string(geometry_field) if geometry_field else "",
                str(primary_key_is_numeric).lower()
            )
        )

        # Add PostgreSQL connection availability flags
        # postgresql_connection_available: True = basic filtering via QGIS API works
        # psycopg2_connection_available: True = advanced features (MVs, indexes) available
        new_layer_variables["infos"]["postgresql_connection_available"] = postgresql_connection_available
        new_layer_variables["infos"]["psycopg2_connection_available"] = psycopg2_connection_available

        # Determine the best display field for exploring expressions
        # Use descriptive text fields when available instead of just primary key
        best_display_field = get_best_display_field(layer)

        # FIX v4.1 Simon 2026-01-16: GARANTIR que display_expression n'est JAMAIS vide
        # Les combobox field ne doivent JAMAIS être vides au chargement d'un layer
        if best_display_field:
            display_expression = best_display_field
        elif primary_key_name:
            display_expression = primary_key_name
        else:
            # Dernier recours : utiliser le premier champ disponible ou "$id"
            fields = layer.fields()
            if fields.count() > 0:
                display_expression = fields[0].name()
                logger.warning(f"No best field or PK found for layer '{name_of(layer)}', using first field '{display_expression}'")
            else:
                display_expression = "$id"
                logger.warning(f"Layer '{name_of(layer)}' has no fields, using $id as fallback")

        logger.info(f"🎯 Display expression for new layer '{name_of(layer)}': '{display_expression}'")

        new_layer_variables["exploring"] = json.loads(
            self.json_template_layer_exploring % (
                escape_json_string(display_expression),
                escape_json_string(display_expression),
                escape_json_string(display_expression)
            )
        )
        # Apply config default for is_linking
        default_is_linking = self._get_default_is_linking()
        new_layer_variables["exploring"]["is_linking"] = default_is_linking
        from ..domain.exploring_tools import selects_by_default
        new_layer_variables["exploring"]["is_selecting"] = selects_by_default(self.CONFIG_DATA)
        new_layer_variables["filtering"] = json.loads(self.json_template_layer_filtering)

        # VERIFICATION v2.9.32: Log default centroid checkbox values to confirm they are False
        logger.debug(f"🔍 Default centroid values for new layer {name_of(layer)}: "
                    f"use_centroids_source_layer={new_layer_variables['filtering']['use_centroids_source_layer']}, "
                    f"use_centroids_distant_layers={new_layer_variables['filtering']['use_centroids_distant_layers']}")

        return new_layer_variables

    def _get_default_is_linking(self):
        """Read DEFAULT_IS_LINKING from config, handling wrapped {value, description} format."""
        try:
            option = self.CONFIG_DATA["CURRENT_PROJECT"]["OPTIONS"]["LAYERS"].get("DEFAULT_IS_LINKING", True)
            if isinstance(option, dict):
                return bool(option.get("value", True))
            return bool(option)
        except (KeyError, TypeError, AttributeError):
            return True

    def _set_layer_variables(self, layer, layer_variables):
        """
        Queue QGIS layer variables for setting in main thread.

        THREAD SAFETY (v2.3.10): This method queues variable operations
        instead of calling QgsExpressionContextUtils directly, as those
        calls must happen in the main GUI thread (finished() method).

        Args:
            layer (QgsVectorLayer): Layer to set variables on
            layer_variables (dict): Dictionary with 'infos', 'exploring', 'filtering' keys
        """
        for key_group in ("infos", "exploring", "filtering"):
            for key in layer_variables[key_group]:
                variable_key = f"filterMate_{key_group}_{key}"
                value_typped, type_returned = self.return_typped_value(
                    layer_variables[key_group][key],
                    'save'
                )
                if type_returned in (list, dict):
                    value_typped = json.dumps(value_typped)
                # THREAD SAFETY: Queue for main thread execution
                self._deferred_layer_variables.append((id_of(layer), variable_key, value_typped))

    def _create_spatial_index(self, layer, layer_props):
        """
        Create spatial index for layer based on provider type.

        For PostgreSQL layers without connection, falls back to QGIS spatial index.

        Args:
            layer (QgsVectorLayer): Layer to index
            layer_props (dict): Layer properties dictionary
        """
        layer_provider_type = layer_props.get("infos", {}).get("layer_provider_type")

        if not layer_provider_type:
            layer_provider_type = detect_layer_provider_type(layer)

        if layer_provider_type == PROVIDER_POSTGRES:
            # Check if psycopg2 connection is available for creating spatial indexes
            # Note: Spatial index creation requires direct database access via psycopg2
            # Basic filtering via setSubsetString works without this
            psycopg2_connection_available = layer_props.get("infos", {}).get("psycopg2_connection_available", False)

            if psycopg2_connection_available:
                try:
                    self.create_spatial_index_for_postgresql_layer(layer, layer_props)
                except (AttributeError, KeyError) as e:
                    logger.debug(f"Could not create spatial index for PostgreSQL layer {id_of(layer)}: {e}")
                    # Fallback to QGIS spatial index
                    self.create_spatial_index_for_layer(layer)
                except Exception as e:  # catch-all safety net: includes psycopg2.Error and RuntimeError
                    if POSTGRESQL_AVAILABLE and psycopg2 and isinstance(e, psycopg2.Error):
                        logger.debug(f"PostgreSQL error creating spatial index: {e}")
                    else:
                        logger.debug(f"Error creating spatial index: {e}")
                    # Fallback to QGIS spatial index
                    self.create_spatial_index_for_layer(layer)
            else:
                # PostgreSQL layer but no psycopg2 connection - use QGIS spatial index
                # Note: Basic filtering via setSubsetString still works fine
                logger.info(f"Using QGIS spatial index for PostgreSQL layer {name_of(layer)} (psycopg2 unavailable)")
                self.create_spatial_index_for_layer(layer)
        else:
            self.create_spatial_index_for_layer(layer)

    def add_project_layer(self, layer):
        """
        Add a spatial layer to the project with all necessary metadata and indexes.

        Args:
            layer (QgsVectorLayer): Layer to add

        Returns:
            bool: True if successful, False otherwise
        """
        if is_point_cloud_layer(layer):
            return self._add_point_cloud_layer(layer)
        if is_raster_layer(layer):
            return self._add_coverage_layer(layer, build_raster_layer_properties, ensure_raster_layer_properties, "raster")

        if not isinstance(layer, QgsVectorLayer) or not layer.isSpatial():
            # Log skipped non-spatial layers
            layer_name = name_of(layer) if hasattr(layer, 'name') else 'unknown'
            logger.debug(f"add_project_layer: Skipping non-spatial layer '{layer_name}'")
            return False

        # Try to load existing properties from database
        layer_variables = self._load_existing_layer_properties(layer)

        if layer_variables:
            self._apply_project_settings(layer, layer_variables,
                                         local={group: dict(values) for group, values in layer_variables.items()})
            # CRITICAL: Validate PostgreSQL layers don't have virtual_id (legacy bug)
            if provider_key_of(layer) == 'postgres':
                primary_key = layer_variables.get("infos", {}).get("primary_key_name")
                if primary_key == "virtual_id":
                    error_msg = self.tr(
                        "PostgreSQL layer '{0}': Corrupted data detected.\n\n"
                        "This layer uses 'virtual_id' which does not exist in PostgreSQL.\n"
                        "This error originates from a previous version of FilterMate.\n\n"
                        "Solution: Remove this layer from the FilterMate project, then re-add it.\n"
                        "Make sure the PostgreSQL table has a PRIMARY KEY defined."
                    ).format(name_of(layer))
                    logger.error(error_msg)
                    raise ValueError(error_msg)

            # Layer exists - apply migration if needed
            self._migrate_legacy_geometry_field(layer_variables, layer)
            self._migrate_unreliable_primary_key(layer_variables, layer)
        else:
            # New layer - search for primary key and build properties
            result = self.search_primary_key_from_layer(layer)
            if self.isCanceled() or result is False:
                return False

            if not isinstance(result, tuple) or len(list(result)) != 4:
                return False

            # Check if PostgreSQL layer using ctid (no PRIMARY KEY)
            primary_key = result[0]
            if provider_key_of(layer) == 'postgres' and primary_key == 'ctid':
                # Store warning for display on main thread in finished()
                # DO NOT call iface.messageBar() here - causes crash (access violation)
                warning_msg = self.tr(
                    "Layer '{0}' has no PRIMARY KEY. "
                    "Limited features: materialized views disabled. "
                    "Recommendation: add a PRIMARY KEY for optimal performance."
                ).format(name_of(layer))
                self._deferred_warnings.append(warning_msg)
                logger.warning(f"PostgreSQL layer without PRIMARY KEY: {name_of(layer)}")

            layer_variables = self._build_new_layer_properties(layer, result)
            self._set_layer_variables(layer, layer_variables)
            self._apply_project_settings(layer, layer_variables)

        # Update properties count if first layer
        if self._properties_count() == 0:
            properties_count = (
                len(layer_variables["infos"]) +
                len(layer_variables["exploring"]) +
                len(layer_variables["filtering"])
            )
            self._layer_properties_count = properties_count

        # Prepare layer properties dict
        layer_props = {
            "infos": layer_variables["infos"],
            "exploring": layer_variables["exploring"],
            "filtering": layer_variables["filtering"]
        }
        layer_props["infos"]["layer_id"] = id_of(layer)

        # Save to database
        self.insert_properties_to_spatialite(id_of(layer), layer_props)
        self._drop_missing_layers(layer_props)

        # Mark spatial index as pending — will be created on-demand during filtering
        # (GeoPackage layers often already have rtree; processing.run is very slow on large layers)
        layer_props["infos"]["spatial_index_pending"] = True

        # Add to project layers dictionary
        self.project_layers[id_of(layer)] = layer_props

        return True

    def _add_point_cloud_layer(self, layer):
        """Register a point cloud layer using only the QgsMapLayer API.

        A point cloud has no fields, primary key or vector geometry: its
        properties come from the domain template instead of the vector
        detection helpers, and no spatial index is scheduled.

        Args:
            layer: QgsPointCloudLayer to register.

        Returns:
            bool: True if the layer was added to project_layers.
        """
        return self._add_coverage_layer(
            layer, build_point_cloud_layer_properties, ensure_point_cloud_layer_properties, "point cloud")

    def _add_coverage_layer(self, layer, build_template, ensure_template, kind_label):
        """Register a raster or point cloud layer from its domain template.

        Args:
            layer: QgsRasterLayer or QgsPointCloudLayer to register.
            build_template: Domain function building the ``PROJECT_LAYERS`` entry.
            ensure_template: Domain function completing a stored entry.
            kind_label: Kind name used in the log messages.

        Returns:
            bool: True if the layer was added to project_layers.
        """
        try:
            crs_authid = layer.crs().authid()
        except (RuntimeError, AttributeError):
            crs_authid = ""
        try:
            qgis_provider = provider_key_of(layer)
        except (RuntimeError, AttributeError):
            qgis_provider = ""

        template = build_template(
            id_of(layer),
            name_of(layer),
            crs_authid,
            qgis_provider,
            self._get_default_is_linking(),
        )
        if not all(section in template for section in ("infos", "exploring", "filtering")):
            logger.warning(f"add_project_layer: no {kind_label} template available, skipping '{name_of(layer)}'")
            return False

        layer_variables = self._load_existing_layer_properties(layer)
        is_new_layer = not layer_variables

        if is_new_layer:
            layer_variables = template
            self._set_layer_variables(layer, layer_variables)
        else:
            ensure_template(layer_variables, template)

        if self._properties_count() == 0:
            properties_count = (
                len(layer_variables["infos"]) +
                len(layer_variables["exploring"]) +
                len(layer_variables["filtering"])
            )
            self._layer_properties_count = properties_count

        layer_props = {
            "infos": layer_variables["infos"],
            "exploring": layer_variables["exploring"],
            "filtering": layer_variables["filtering"]
        }
        layer_props["infos"]["layer_id"] = id_of(layer)

        if is_new_layer:
            self.insert_properties_to_spatialite(id_of(layer), layer_props)

        self.project_layers[id_of(layer)] = layer_props
        logger.info(
            f"add_project_layer: registered {kind_label} layer '{name_of(layer)}' "
            f"(provider={qgis_provider}, crs={crs_authid}, new={is_new_layer})"
        )
        return True

    def remove_project_layer(self, layer):
        """
        Remove a layer from project tracking.

        Args:
            layer: Filterable layer object (vector or point cloud) or layer ID string to remove

        Returns:
            bool: True if successful, False otherwise
        """
        # Handle both layer objects and str (layer_id) for backwards compatibility
        if isinstance(layer, get_filterable_layer_types() or (QgsVectorLayer,)):
            layer_id = id_of(layer)
        elif isinstance(layer, str):
            layer_id = layer
        else:
            logger.warning(f"remove_project_layer: unexpected type {type(layer)}, expected a filterable layer or str")
            return False

        if layer_id not in self.project_layers:
            logger.debug(f"remove_project_layer: layer_id '{layer_id}' not found in project_layers (may already be removed)")
            return True  # Not an error - layer may have already been removed

        try:
            # Nothing is saved here: save_variables_from_layer(layer_id) only logged "Expected QgsVectorLayer,
            # got str", and the former save_style_from_layer_id put a default style in the user's data source
            # (GPKG / PostgreSQL layer_styles) or a .qml next to it, never read back.
            del self.project_layers[layer_id]
            logger.debug(f"remove_project_layer: successfully removed layer '{layer_id}'")
            return True
        except (RuntimeError, OSError, KeyError, AttributeError) as e:
            logger.error(f"remove_project_layer: error removing layer '{layer_id}': {e}")
            return False

    def cleanup_postgresql_virtual_id_layers(self):
        """
        Clean up PostgreSQL layers that incorrectly use virtual_id.

        This is a migration function to fix layers affected by the virtual_id bug
        where PostgreSQL layers were allowed to use virtual fields that don't exist
        in the actual database.

        Returns:
            list: List of layer IDs that were cleaned up
        """
        cleaned_layer_ids = []

        try:
            with self._safe_spatialite_connect() as conn:
                cur = conn.cursor()

                # Find all layers with virtual_id as primary key
                cur.execute("""
                    SELECT DISTINCT layer_id, meta_value
                    FROM fm_project_layers_properties
                    WHERE fk_project = ?
                      AND meta_key = 'primary_key_name'
                      AND meta_value = 'virtual_id'
                """, (str(self.project_uuid),))

                problematic_layers = cur.fetchall()

                for layer_id, _ in problematic_layers:
                    # Check if this is a PostgreSQL layer
                    cur.execute("""
                        SELECT meta_value
                        FROM fm_project_layers_properties
                        WHERE fk_project = ?
                          AND layer_id = ?
                          AND meta_key = 'layer_provider'
                    """, (str(self.project_uuid), layer_id))

                    provider_result = cur.fetchone()
                    if provider_result and provider_result[0] == 'postgresql':
                        logger.warning(f"Removing corrupted PostgreSQL layer {layer_id} with virtual_id")

                        # Delete all properties for this layer
                        cur.execute("""
                            DELETE FROM fm_project_layers_properties
                            WHERE fk_project = ? AND layer_id = ?
                        """, (str(self.project_uuid), layer_id))

                        cleaned_layer_ids.append(layer_id)

                conn.commit()
                cur.close()

            if cleaned_layer_ids:
                logger.info(f"Cleaned up {len(cleaned_layer_ids)} PostgreSQL layers with virtual_id: {cleaned_layer_ids}")

        except (OSError, RuntimeError) as e:
            logger.error(f"Error during PostgreSQL virtual_id cleanup: {e}")

        return cleaned_layer_ids

    def _migrate_unreliable_primary_key(self, layer_variables, layer):
        """Choose again a stored key PROVEN not to be a key (2026-10-17).

        Layers registered before filtermate_core.domain.stable_key may hold "the first
        integer field" ('population') or "the first field" as their key, and
        their properties are read back from the project database. A stored key
        is replaced only when:

        - its field no longer exists (the 'virtual_id' expression field, a
          legacy pseudo 'fid');
        - on a local layer: its values are proven NOT unique or hold NULL
          (``key_field_is_unique`` is False). Unique values, or a layer too
          large to prove it, keep the stored key;
        - on a web service / remote file (never scanned): it is ``fid`` or a
          name that is not a key name (``population``).

        Declared keys and PostgreSQL layers keep theirs.
        """
        infos = layer_variables.get("infos", {})
        stored = infos.get("primary_key_name")
        if not isinstance(stored, str) or not stored or stored == 'ctid':
            return
        try:
            if provider_key_of(layer) == 'postgres':
                return
            fields = layer.fields()
            names = [field.name() for field in fields]
            declared = [fields[index].name() for index in layer.primaryKeyAttributes()]
        except (RuntimeError, AttributeError, IndexError):
            return
        try:
            from ...filtermate_core.domain.source_capability import classify_layer
            from ...filtermate_core.domain.stable_key import FEATURE_ID_KEY, looks_like_key_name
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify_layer
            from filtermate_core.domain.stable_key import FEATURE_ID_KEY, looks_like_key_name
        if stored in declared or stored == FEATURE_ID_KEY:
            return
        capability = classify_layer(layer)
        if stored not in names:
            pass  # gone: chosen again
        elif capability.is_remote:
            if looks_like_key_name(stored) and stored.lower() != 'fid':
                return
        else:
            unique = self._key_field_is_unique(layer, stored)
            if unique is not False:
                return
        result = self.search_primary_key_from_layer(layer)
        if not isinstance(result, tuple) or len(result) != 4 or result[0] == stored:
            return
        infos["primary_key_name"], infos["primary_key_idx"], infos["primary_key_type"], \
            infos["primary_key_is_numeric"] = result
        logger.info(f"Layer '{name_of(layer)}': stored key '{stored}' is no unique key, now '{result[0]}'")

    @staticmethod
    def _key_field_is_unique(layer, name):
        """adapters.qgis.source_capability_probe.key_field_is_unique (None without it)."""
        try:
            from ...adapters.qgis.source_capability_probe import key_field_is_unique
        except ImportError:
            return None
        return key_field_is_unique(layer, name)

    @staticmethod
    def _stable_key_choice(layer):
        """adapters.qgis.source_capability_probe.stable_key_for_layer (names only without it)."""
        try:
            from ...adapters.qgis.source_capability_probe import stable_key_for_layer
            return stable_key_for_layer(layer)
        except ImportError:
            try:
                from ...filtermate_core.domain.source_capability import classify_layer
                from ...filtermate_core.domain.stable_key import FEATURE_ID, FEATURE_ID_KEY, NONE, KeyChoice, choose_key
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.domain.source_capability import classify_layer
                from filtermate_core.domain.stable_key import FEATURE_ID, FEATURE_ID_KEY, NONE, KeyChoice, choose_key
            capability = classify_layer(layer)
            fields = layer.fields()
            declared = [fields[index].name() for index in layer.primaryKeyAttributes()]
            choice = choose_key([field.name() for field in fields], declared, local=not capability.is_remote)
            if choice.origin == FEATURE_ID and not capability.lists_feature_ids:
                return KeyChoice(None, NONE)
            if choice.origin == NONE and capability.lists_feature_ids:
                return KeyChoice(FEATURE_ID_KEY, FEATURE_ID)
            return choice

    def search_primary_key_from_layer(self, layer):
        """
        Search for a primary key field in the layer.

        1. Layer's declared primary key attributes (always trusted)
        2. PostgreSQL without a declared key: unchanged (exact names, uuid
           patterns, numeric id patterns, then 'ctid')
        3. Other layers (2026-10-17): filtermate_core.domain.stable_key, shared with the
           OGR backend. On a local layer a field named like a key (id, *_id,
           id_*, uuid*, objectid, gid, ogc_fid, cleabs, gml_id, fid...) is kept
           only when its values are proven unique and never NULL (one read of
           the field, in this task); on a web service the known unique names
           are trusted. Otherwise the QGIS feature id, stored as '$id' (no
           field of that name: OGR SQL ``fid``, QGIS expression ``$id``); on a
           web service or a virtual layer the OGR backend then refuses a
           key-list filter. Never "the first integer / the first field":
           ``"population" IN (...)`` kept every feature sharing a population
           with a selected one.

        Args:
            layer (QgsVectorLayer): Layer to search

        Returns:
            tuple: (field_name, field_index, field_type, is_numeric) or False if canceled
        """
        layer_provider = provider_key_of(layer)

        # Skip expensive featureCount() for non-PostgreSQL providers
        # (GeoPackage iterates all features internally — very slow on 100k+ rows)
        if layer_provider == 'postgres':
            feature_count = layer.featureCount()
        else:
            feature_count = -1  # Unknown — will trust PK attributes

        # CRITICAL FIX: For PostgreSQL layers, ALWAYS trust declared primary key
        # without checking uniqueness to avoid freeze on large tables.
        # uniqueValues() loads ALL values in memory = freeze on 100k+ rows
        is_postgresql = (layer_provider == 'postgres')

        # For PostgreSQL or unknown feature count, trust primary key attributes
        if feature_count == -1:
            logger.debug(f"Layer {name_of(layer)} has unknown feature count (-1), using primary key attributes directly")

        # 1. Check provider-declared primary key (always trust)
        primary_key_index = layer.primaryKeyAttributes()
        if len(primary_key_index) > 0:
            for field_id in primary_key_index:
                if self.isCanceled():
                    return False
                field = layer.fields()[field_id]

                # CRITICAL: For PostgreSQL, ALWAYS trust declared PK (no uniqueValues check)
                # PostgreSQL enforces PRIMARY KEY constraint at database level
                if is_postgresql:
                    logger.debug(f"PostgreSQL layer: trusting declared primary key '{field.name()}' (no uniqueness check)")
                    return (field.name(), field_id, field.typeName(), field.isNumeric())

                # For unknown feature count, trust the declared primary key
                if feature_count == -1:
                    logger.debug(f"Using declared primary key: {field.name()}")
                    return (field.name(), field_id, field.typeName(), field.isNumeric())

                # CRITICAL FIX: Trust declared primary key without uniqueValues() verification
                # uniqueValues() is NOT thread-safe and causes access violations in QgsTask
                # If a field is declared as primary key by the provider, trust it
                logger.debug(f"Trusting declared primary key '{field.name()}' (avoiding thread-unsafe uniqueValues)")
                return (field.name(), field_id, field.typeName(), field.isNumeric())

        if is_postgresql:
            return self._search_postgresql_key_without_declared_key(layer)

        # No declared primary key (filtermate_core.domain.stable_key)
        logger.debug(f"Layer '{name_of(layer)}': No declared PRIMARY KEY, searching for suitable ID field")
        if self.isCanceled():
            return False
        try:
            from ...filtermate_core.domain.stable_key import FEATURE_ID_KEY, NONE
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.stable_key import FEATURE_ID_KEY, NONE
        choice = self._stable_key_choice(layer)
        if choice.is_field:
            fields = layer.fields()
            field_idx = fields.indexFromName(choice.name)
            field = fields[field_idx]
            logger.info(f"Layer '{name_of(layer)}': key field '{field.name()}' ({choice.origin}), using as primary key")
            return (field.name(), field_idx, field.typeName(), field.isNumeric())
        if choice.origin == NONE:
            logger.warning(
                f"Layer '{name_of(layer)}' ({provider_key_of(layer)}): no unique key field "
                "(declared key, id, gml_id, cleabs, objectid...). Filters by feature list "
                "will be refused on this layer; attribute and spatial filters still work."
            )
        else:
            logger.info(f"Layer '{name_of(layer)}': no proven unique key field, using the QGIS feature id")
        return (FEATURE_ID_KEY, -1, 'Integer64', True)

    # PostgreSQL layers without a declared key (unchanged since v4.0.7)
    PG_PK_EXACT_NAMES = ['id', 'fid', 'pk', 'gid', 'ogc_fid', 'objectid', 'oid', 'rowid']
    PG_UUID_PATTERNS = ['uuid', 'guid']
    PG_ID_PATTERNS = ['_id', 'id_', 'identifier', 'feature_id', 'object_id']

    def _search_postgresql_key_without_declared_key(self, layer):
        """Key of a PostgreSQL layer without a declared key: exact names, uuid, numeric id patterns, ctid."""
        for field in layer.fields():
            if self.isCanceled():
                return False
            if field.name().lower() in self.PG_PK_EXACT_NAMES:
                field_idx = layer.fields().indexFromName(field.name())
                logger.info(f"Layer '{name_of(layer)}': Found exact PK name '{field.name()}', using as primary key")
                return (field.name(), field_idx, field.typeName(), field.isNumeric())
        for field in layer.fields():
            if self.isCanceled():
                return False
            if any(pattern in field.name().lower() for pattern in self.PG_UUID_PATTERNS):
                field_idx = layer.fields().indexFromName(field.name())
                logger.info(f"Layer '{name_of(layer)}': Found UUID field '{field.name()}', using as primary key")
                return (field.name(), field_idx, field.typeName(), field.isNumeric())
        for field in layer.fields():
            if self.isCanceled():
                return False
            if field.isNumeric() and any(pattern in field.name().lower() for pattern in self.PG_ID_PATTERNS):
                field_idx = layer.fields().indexFromName(field.name())
                logger.info(f"Layer '{name_of(layer)}': Found numeric ID field '{field.name()}', using as primary key")
                return (field.name(), field_idx, field.typeName(), field.isNumeric())
        logger.warning(
            f"PostgreSQL layer '{name_of(layer)}': No primary key or ID field found.\n"
            "   FilterMate will use 'ctid' (PostgreSQL internal identifier) with limitations:\n"
            "   - Attribute filtering: OK\n"
            "   - Basic geometry filtering: OK\n"
            "   - Materialized views: disabled (reduced performance)\n"
            "   - Filter history: limited\n"
            "   Recommendation: Add a PRIMARY KEY for optimal performance."
        )
        return ('ctid', -1, 'tid', False)

    def create_spatial_index_for_postgresql_layer(self, layer, layer_props):
        """
        Create PostgreSQL spatial indexes (GIST + primary key) with performance optimizations.

        PERFORMANCE OPTIMIZATIONS (v2.4.0):
        - Uses connection pooling to avoid connection overhead
        - Check if indexes already exist before creating (avoids slow CREATE IF NOT EXISTS)
        - Skip CLUSTER operation at init (very slow on large tables, ~minutes for 100k+ rows)
        - Only run ANALYZE if table has no statistics (check pg_statistic first)

        Args:
            layer (QgsVectorLayer): PostgreSQL layer
            layer_props (dict): Layer properties with schema, table, geometry field, primary key

        Returns:
            bool: True if successful, False otherwise
        """
        if layer is None or layer_props is None:
            return False

        if "infos" not in layer_props:
            logger.warning("layer_props missing 'infos' dictionary, skipping spatial index creation")
            return False

        required_keys = ["layer_schema", "layer_name", "layer_geometry_field", "primary_key_name"]
        infos = layer_props["infos"]
        missing_keys = [k for k in required_keys if k not in infos or infos[k] is None]

        if missing_keys:
            logger.warning(f"layer_props['infos'] missing required keys: {missing_keys}, skipping spatial index creation")
            return False

        schema = infos["layer_schema"]
        table = infos["layer_name"]
        geometry_field = infos["layer_geometry_field"]
        primary_key_name = infos["primary_key_name"]

        # PERFORMANCE v2.4.0: Use connection pooling if available
        use_pooled = CONNECTION_POOL_AVAILABLE and pooled_connection_from_layer is not None

        if use_pooled:
            # Use pooled connection (auto-released on exit)
            try:
                with pooled_connection_from_layer(layer) as (connexion, source_uri):
                    if connexion is None:
                        logger.warning(f"Cannot create spatial index for PostgreSQL layer {name_of(layer)}: no database connection (pooled)")
                        return False
                    return self._create_postgresql_indexes(connexion, schema, table, geometry_field, primary_key_name, name_of(layer))
            except (RuntimeError, OSError, AttributeError) as e:
                logger.error(f"Pooled connection error for spatial index: {e}")
                # Fallback to non-pooled connection
                use_pooled = False

        if not use_pooled:
            connexion, source_uri = get_datasource_connexion_from_layer(layer)

            # CRITICAL FIX: Check if connexion is None (PostgreSQL unavailable or connection failed)
            if connexion is None:
                logger.warning(f"Cannot create spatial index for PostgreSQL layer {name_of(layer)}: no database connection")
                return False

            try:
                return self._create_postgresql_indexes(connexion, schema, table, geometry_field, primary_key_name, name_of(layer))
            finally:
                try:
                    connexion.close()
                except (OSError, AttributeError) as e:
                    logger.debug(f"Could not close connection: {e}")

        return True

    def _create_postgresql_indexes(self, connexion, schema, table, geometry_field, primary_key_name, layer_name):
        """
        Internal method to create PostgreSQL indexes.

        Args:
            connexion: Active PostgreSQL connection
            schema: Schema name
            table: Table name
            geometry_field: Geometry column name
            primary_key_name: Primary key column name
            layer_name: Layer name for logging

        Returns:
            bool: True if successful
        """
        try:
            # Sanitize all identifiers from QGIS URI metadata
            safe_schema = sanitize_sql_identifier(schema)
            safe_table = sanitize_sql_identifier(table)
            safe_geom = sanitize_sql_identifier(geometry_field)
            safe_pk = sanitize_sql_identifier(primary_key_name)

            with connexion.cursor() as cursor:
                # PERFORMANCE: Check if GIST index already exists before creating
                gist_index_name = sanitize_sql_identifier(f"{schema}_{table}_{geometry_field}_idx")
                cursor.execute("""
                    SELECT 1 FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s AND indexname = %s
                """, (schema, table, gist_index_name))
                gist_exists = cursor.fetchone() is not None

                if not gist_exists:
                    logger.debug(f"Creating GIST spatial index on {safe_schema}.{safe_table}.{safe_geom}")
                    cursor.execute(
                        f'CREATE INDEX {gist_index_name} '
                        f'ON "{safe_schema}"."{safe_table}" USING GIST ("{safe_geom}");'
                    )
                else:
                    logger.debug(f"GIST index {gist_index_name} already exists, skipping")

                # PERFORMANCE: Check if primary key index already exists
                # Note: PostgreSQL auto-creates index for PRIMARY KEY, but not for manual 'id' fields
                pk_index_name = sanitize_sql_identifier(f"{schema}_{table}_{primary_key_name}_idx")
                cursor.execute("""
                    SELECT 1 FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s AND indexname = %s
                """, (schema, table, pk_index_name))
                pk_exists = cursor.fetchone() is not None

                if not pk_exists and primary_key_name != 'ctid':
                    logger.debug(f"Creating unique index on {safe_schema}.{safe_table}.{safe_pk}")
                    try:
                        cursor.execute(
                            f'CREATE UNIQUE INDEX {pk_index_name} '
                            f'ON "{safe_schema}"."{safe_table}" ("{safe_pk}");'
                        )
                    except (RuntimeError, OSError) as e:
                        # May fail if column has duplicates - not critical
                        logger.debug(f"Could not create unique index on {safe_pk}: {e}")
                else:
                    logger.debug(f"PK index for {safe_pk} already exists or not needed, skipping")

                # PERFORMANCE: Skip CLUSTER at init - it's very slow on large tables
                # CLUSTER will be done lazily during first filter if beneficial
                # (Removed: ALTER TABLE ... CLUSTER ON ...)

                # PERFORMANCE: Only ANALYZE if table has no statistics
                cursor.execute("""
                    SELECT 1 FROM pg_statistic s
                    JOIN pg_class c ON s.starelid = c.oid
                    JOIN pg_namespace n ON c.relnamespace = n.oid
                    WHERE n.nspname = %s AND c.relname = %s
                    LIMIT 1
                """, (schema, table))
                has_stats = cursor.fetchone() is not None

                if not has_stats:
                    logger.debug(f"Running ANALYZE on {safe_schema}.{safe_table} (no statistics found)")
                    cursor.execute(f'ANALYZE "{safe_schema}"."{safe_table}";')
                else:
                    logger.debug(f"Table {safe_schema}.{safe_table} already has statistics, skipping ANALYZE")

            connexion.commit()
            logger.info(f"PostgreSQL layer {layer_name}: spatial index setup completed")
        except (RuntimeError, OSError, AttributeError) as e:
            logger.warning(f"Error creating spatial index for PostgreSQL layer {layer_name}: {e}")
            return False

        if self.isCanceled():
            return False

        return True

    def create_spatial_index_for_layer(self, layer):
        """
        Create QGIS spatial index for a layer.

        Args:
            layer (QgsVectorLayer): Layer to index

        Returns:
            bool: True if successful or index already exists, False if canceled
        """
        try:
            if not layer.isSpatial():
                return True

            if layer.hasSpatialIndex() != QgsFeatureSource.SpatialIndexPresence.SpatialIndexNotPresent:
                return True

            if layer.featureCount() == 0:
                return True

            # Check for at least one valid geometry (sample first 10 features max)
            has_valid_geom = False
            request = QgsFeatureRequest().setLimit(10)
            for feature in layer.getFeatures(request):
                if feature.hasGeometry() and not feature.geometry().isNull():
                    has_valid_geom = True
                    break
                if self.isCanceled():
                    return False

            if not has_valid_geom:
                return True

            # Create spatial index
            alg_params_createspatialindex = {"INPUT": layer}
            from ...infrastructure.utils.processing_context import worker_processing_context
            # 2026-10-17: an explicit context: never built from the project / canvas in the worker
            processing.run('qgis:createspatialindex', alg_params_createspatialindex,
                           context=worker_processing_context())

            if self.isCanceled():
                return False

        except (RuntimeError, AttributeError) as e:
            safe_log(logger, logging.WARNING,
                    f"Failed to create spatial index for layer {name_of(layer)}: {str(e)}")

        return True

    def save_variables_from_layer(self, layer, layer_properties=[]):
        """
        Save layer variables to Spatialite database.

        Args:
            layer (QgsVectorLayer): Layer to save variables for
            layer_properties (list): List of (key_group, key) tuples, or empty for all properties
        """
        layer_all_properties_flag = False
        if not isinstance(layer, QgsVectorLayer):
            logger.error(f"save_variables_from_layer: Expected QgsVectorLayer, got {type(layer).__name__}")
            return

        if len(layer_properties) == 0:
            layer_all_properties_flag = True

        if id_of(layer) in self.PROJECT_LAYERS.keys():
            with self._safe_spatialite_connect() as conn:
                cur = conn.cursor()

                try:
                    if layer_all_properties_flag is True:
                        for key_group in ("infos", "exploring", "filtering"):
                            for key, value in self.PROJECT_LAYERS[id_of(layer)][key_group].items():
                                value_typped, type_returned = self.return_typped_value(value, 'save')
                                if type_returned in (list, dict):
                                    value_typped = json.dumps(value_typped)
                                variable_key = f"filterMate_{key_group}_{key}"
                                # THREAD SAFETY (v2.3.10): Queue for main thread execution
                                self._deferred_layer_variables.append((id_of(layer), variable_key, value_typped))
                                self.savingLayerVariable.emit(layer, variable_key, value_typped, type_returned)
                                cur.execute(
                                    """INSERT INTO fm_project_layers_properties
                                       VALUES(?, datetime(), ?, ?, ?, ?, ?)""",
                                    (
                                        str(uuid.uuid4()),
                                        str(self.project_uuid),
                                        id_of(layer),
                                        key_group,
                                        key,
                                        value_typped.replace("\'", "\'\'") if type_returned in (str, dict, list) else value_typped
                                    )
                                )
                        # PERF 2026-09-12: one commit for the whole layer, not one per row
                        conn.commit()
                    else:
                        for layer_property in layer_properties:
                            if layer_property[0] in ("infos", "exploring", "filtering"):
                                if layer_property[0] in self.PROJECT_LAYERS[id_of(layer)] and layer_property[1] in self.PROJECT_LAYERS[id_of(layer)][layer_property[0]]:
                                    value = self.PROJECT_LAYERS[id_of(layer)][layer_property[0]][layer_property[1]]
                                    value_typped, type_returned = self.return_typped_value(value, 'save')
                                    if type_returned in (list, dict):
                                        value_typped = json.dumps(value_typped)
                                    variable_key = f"filterMate_{layer_property[0]}_{layer_property[1]}"
                                    # THREAD SAFETY (v2.3.10): Queue for main thread execution
                                    self._deferred_layer_variables.append((id_of(layer), variable_key, value_typped))
                                    self.savingLayerVariable.emit(layer, variable_key, value_typped, type_returned)
                                    cur.execute(
                                        """INSERT INTO fm_project_layers_properties
                                           VALUES(?, datetime(), ?, ?, ?, ?, ?)""",
                                        (
                                            str(uuid.uuid4()),
                                            str(self.project_uuid),
                                            id_of(layer),
                                            layer_property[0],
                                            layer_property[1],
                                            value_typped.replace("\'", "\'\'") if type_returned in (str, dict, list) else value_typped
                                        )
                                    )
                        # PERF 2026-09-12: one commit for the whole batch, not one per row
                        conn.commit()
                finally:
                    cur.close()

    def remove_variables_from_all_layers(self):
        """
        Remove variables from all layers in the project.

        Returns:
            bool: True if successful, False if canceled or failed
        """
        if len(self.project_layers) == 0:
            if len(self.layers) > 0:
                # 2026-11-24: each layer given, of any kind (a raster first left `layer` unbound: UnboundLocalError,
                # nothing registered), by its own id: the layers of the same name, read from the project in this
                # worker, lost their variables too
                for layer_obj in self.layers:
                    layer = layer_obj[0] if isinstance(layer_obj, tuple) and len(layer_obj) == 3 else layer_obj
                    try:
                        layer_id = layer if isinstance(layer, str) else id_of(layer)
                    except (AttributeError, RuntimeError):  # not a layer, or deleted
                        continue
                    if layer_id:
                        # THREAD SAFETY (v2.3.10): Queue for main thread execution
                        self._deferred_layer_variables.append((layer_id, None, None))
                    if self.isCanceled():
                        return False
            else:
                return False
        else:
            for layer_id in self.project_layers:
                if "infos" not in self.project_layers[layer_id]:
                    continue
                if "layer_name" not in self.project_layers[layer_id]["infos"]:
                    continue

                result_layers = [layer for layer in self.PROJECT.mapLayersByName(self.project_layers[layer_id]["infos"]["layer_name"]) if id_of(layer) == layer_id]
                if len(result_layers) > 0:
                    result_layer = result_layers[0]
                    # THREAD SAFETY (v2.3.10): Queue for main thread execution
                    self._deferred_layer_variables.append((id_of(result_layer), None, None))

                if self.isCanceled():
                    return False

        return True

    def select_properties_from_spatialite(self, layer_id):
        """
        Select layer properties from Spatialite database.

        Uses retry logic to handle database lock contention from concurrent access.

        Args:
            layer_id (str): Layer ID to select properties for

        Returns:
            list: List of (meta_type, meta_key, meta_value) tuples
        """
        def do_select():
            with self._safe_spatialite_connect() as conn:
                cur = conn.cursor()
                cur.execute(
                    """SELECT meta_type, meta_key, meta_value, id FROM fm_project_layers_properties
                       WHERE fk_project = ? and layer_id = ?""",
                    (str(self.project_uuid), layer_id)
                )
                results = cur.fetchall()
                logger.debug(f"📖 Loaded {len(results)} properties from DB for layer {layer_id}")
                cur.close()
                return results

        return sqlite_execute_with_retry(
            do_select,
            operation_name=f"select properties for layer {layer_id}"
        )

    def insert_properties_to_spatialite(self, layer_id, layer_props):
        """
        Insert layer properties into Spatialite database.

        Uses retry logic to handle database lock contention from concurrent access.

        Args:
            layer_id (str): Layer ID
            layer_props (dict): Dictionary of layer properties to insert
        """
        def do_insert():
            with self._safe_spatialite_connect() as conn:
                try:
                    # Begin explicit transaction for better lock management
                    conn.execute('BEGIN IMMEDIATE')
                    cur = conn.cursor()
                    for key_group in layer_props:
                        for key in layer_props[key_group]:
                            value_typped, type_returned = self.return_typped_value(layer_props[key_group][key], 'save')
                            if type_returned in (list, dict):
                                value_typped = json.dumps(value_typped)
                            cur.execute(
                                """INSERT INTO fm_project_layers_properties
                                   VALUES(?, datetime(), ?, ?, ?, ?, ?)""",
                                (
                                    f"{ROW_AS_IS}{uuid.uuid4()}",  # written as is (2026-11-24): no doubled quote
                                    str(self.project_uuid),
                                    layer_id,
                                    key_group,
                                    key,
                                    str(value_typped) if type_returned is bool  # 'True', not 1 (2026-11-24)
                                    else value_typped
                                )
                            )
                    conn.commit()
                    cur.close()
                    return True
                except (sqlite3.Error, OSError, ValueError) as e:
                    logger.debug(f"Error inserting properties to Spatialite: {e}")
                    try:
                        conn.rollback()
                    except (sqlite3.Error, OSError):
                        pass
                    raise

        sqlite_execute_with_retry(
            do_insert,
            operation_name=f"insert properties for layer {layer_id}"
        )

    def can_cast(self, dest_type, source_value):
        """
        Check if a value can be cast to a destination type.
        Delegates to centralized type_utils.can_cast().

        Args:
            dest_type (type): Target type
            source_value: Value to cast

        Returns:
            bool: True if castable, False otherwise
        """
        return can_cast(dest_type, source_value)

    def return_typped_value(self, value_as_string, action=None):
        """
        Convert string value to typed value with type detection.
        Delegates to centralized type_utils.return_typed_value().

        Args:
            value_as_string: String value to convert
            action (str): 'save' or 'load' to handle JSON serialization

        Returns:
            tuple: (typed_value, type_returned)
        """
        return return_typed_value(value_as_string, action)

    def cancel(self):
        """Handle task cancellation.

        CRASH FIX (v2.8.6): Check if QGIS is alive before calling QgsMessageLog.
        During QGIS shutdown (QgsTaskManager::cancelAll), the C++ objects may
        already be destroyed, causing Windows fatal access violation.

        CRASH FIX (v2.8.7): Strengthened protection - skip ALL logging during cancel.
        The is_qgis_alive() check is not sufficient because QgsMessageLog may be
        destroyed before QApplication during QgsApplication::~QgsApplication().
        Since cancel() is often called during shutdown, we now avoid QgsMessageLog
        entirely in this method to prevent the Windows fatal exception.
        """
        # CRASH FIX (v2.8.7): Do NOT use QgsMessageLog in cancel() method.
        # During QGIS shutdown, QgsTaskManager::cancelAll() is called, and
        # QgsMessageLog may already be destroyed even if QApplication exists.
        # Use Python logger only (file-based, safe during shutdown).
        try:
            logger.info(f'"{self.description()}" task was canceled')
        except Exception:  # nosec B110 - catch-all safety net: logger may be destroyed during QGIS shutdown
            pass

        # Call parent cancel without any QGIS API calls
        super().cancel()

    def finished(self, result):
        """
        Handle task completion and emit results.

        CRITICAL: Signals must be emitted and disconnected BEFORE displaying messages
        to avoid "wrapped C/C++ object has been deleted" errors.

        STABILITY FIX v2.3.9: Uses safe_emit() and safe_disconnect() from object_safety
        module to prevent access violations on certain machines.

        THREAD SAFETY FIX v2.3.10: Applies deferred layer variable operations that were
        queued during run() execution. QgsExpressionContextUtils must be called from
        the main GUI thread to avoid access violations.

        Args:
            result (bool): Task result
        """
        logger.info(f"LayersManagementEngineTask.finished(): task_action={self.task_action}, result={result}, project_layers count={len(self.project_layers) if self.project_layers else 0}")
        facts = getattr(self, '_layer_facts', None)
        if facts is not None:  # the worker ended: the layers answer for themselves again
            facts.release()
        if self.isCanceled():
            # QGIS cancels dependent tasks when their project/layers disappear. The
            # taskTerminated slot releases the pending counter; publishing here would
            # replay old variables, questions or results after the project changed.
            self.changed_layer_ids[:] = []
            self._deferred_layer_variables.clear()
            self._deferred_warnings.clear()
            (getattr(self, 'settings_to_ask', None) or {}).clear()
            return
        run_started = getattr(self, '_perf_run_started', None)
        if run_started is not None:
            # PERF 2026-09-12: worker run + wait for the main thread, per layer task
            logger.info(f"⏱ layer_task_{self.task_action}: {(time.perf_counter() - run_started) * 1000:.0f} ms "
                        f"({len(self.layers) if self.layers else 0} layer(s))")

        # THREAD SAFETY (v2.3.10): Apply deferred layer variable operations
        # These operations MUST happen in the main thread (finished() runs in main thread)
        # CRASH FIX (v2.3.12): Use safe wrapper functions that re-fetch and validate
        # the layer immediately before C++ operations to prevent access violations
        # CRASH FIX (v2.4.7): Process events BEFORE applying layer variables to
        # allow any pending layer deletions to complete, reducing race condition window
        # CRASH FIX (v2.4.8): Check if QGIS is alive before any layer operations
        # CRASH FIX (v2.4.9): Use QTimer.singleShot(0) to defer layer variable operations
        # to the next event loop iteration. This ensures all pending layer deletions
        # are fully processed before we access the layers, preventing access violations.
        if self._deferred_layer_variables:
            # Early exit if QGIS is shutting down - prevents access violations
            if not is_qgis_alive():
                logger.debug("QGIS is not alive, skipping deferred layer variable operations")
                self._deferred_layer_variables.clear()
            else:
                logger.debug(f"Scheduling {len(self._deferred_layer_variables)} deferred layer variable operations")

                # Copy the list to avoid modification during iteration
                # and clear immediately so task can be fully cleaned up
                operations_to_apply = list(self._deferred_layer_variables)
                self._deferred_layer_variables.clear()
                # 2026-11-24: a variable the panel writes from now on wins over the value queued here, and the project
                # is modified when a setting it carries changes
                try:
                    from ...infrastructure.utils import layer_settings
                    queued_at = getattr(self, '_queued_at', None)
                    if queued_at is None:
                        queued_at = layer_settings.write_epoch()
                except ImportError:  # test doubles of the plugin packages
                    layer_settings, queued_at = None, 0

                # CRASH FIX (v2.4.9): Use QTimer.singleShot(0) to defer operations
                # to the next event loop cycle. This provides a complete "round-trip"
                # through Qt's event loop, ensuring all pending layer deletions
                # are fully processed before we touch any layers.
                # On Windows, access violations from deleted C++ objects are FATAL
                # and cannot be caught by Python's try/except.
                def apply_deferred_layer_variables():
                    """Apply layer variables in next event loop iteration."""
                    try:
                        # Final QGIS alive check before operations
                        if not is_qgis_alive():
                            logger.debug("QGIS not alive in deferred callback, skipping layer variables")
                            return

                        # PERF 2026-09-12: group the queue per layer so each layer
                        # goes through the crash-safety gates ONCE and receives
                        # all its variables in a single batched write, instead of
                        # 42 gated writes (each with a processEvents() on Windows).
                        # Order is preserved: a "clear" entry flushes the pending
                        # batch for that layer before being applied.
                        pending_batches = {}  # layer_id -> dict(variable_key -> value)
                        batch_order = []

                        def _flush_batch(target_layer_id):
                            variables = pending_batches.pop(target_layer_id, None)
                            changed = False
                            if variables and layer_settings is not None:
                                variables = {name: value for name, value in variables.items()
                                             if not layer_settings.written_since(target_layer_id, name, queued_at)}
                                changed = layer_settings.settings_change(target_layer_id, variables)
                            if not variables:
                                return
                            written, ok = safe_set_layer_variables_batch(target_layer_id, variables)
                            if not ok:
                                logger.debug(f"Could not set {len(variables)} layer variables for {target_layer_id} (layer may be deleted)")
                            elif written:
                                logger.debug(f"Set {written}/{len(variables)} layer variables for {target_layer_id} (rest unchanged)")
                            if ok and layer_settings is not None:
                                # The layer says this version wrote its settings; the project is modified if one changed
                                layer_settings.settings_written(layer_id=target_layer_id, changed=changed)

                        for layer_id, variable_key, value in operations_to_apply:
                            if variable_key is None:
                                if not is_qgis_alive():
                                    logger.debug("QGIS became unavailable during layer variable loop")
                                    break
                                _flush_batch(layer_id)
                                # Clear the variables of FilterMate (2026-11-24: safe_set_layer_variables(id, {})
                                # did nothing, and a fresh reload found the settings of the project again)
                                if layer_settings is not None:
                                    layer_settings.clear_filtermate_variables(layer_id)
                                continue
                            if layer_id not in pending_batches:
                                pending_batches[layer_id] = {}
                                batch_order.append(layer_id)
                            pending_batches[layer_id][variable_key] = value

                        for layer_id in batch_order:
                            # Re-check QGIS alive status for each layer
                            if not is_qgis_alive():
                                logger.debug("QGIS became unavailable during layer variable loop")
                                break
                            _flush_batch(layer_id)
                    except (RuntimeError, AttributeError, TypeError) as e:
                        logger.warning(f"Error in deferred layer variable callback: {e}")

                # Schedule for next event loop iteration (0ms timeout)
                QTimer.singleShot(0, apply_deferred_layer_variables)

        # THREAD SAFETY: Display deferred warnings on main thread
        # These warnings were collected during run() but couldn't be displayed there
        if self._deferred_warnings:
            for warning_msg in self._deferred_warnings:
                iface.messageBar().pushMessage(
                    "FilterMate",
                    warning_msg,
                    Qgis.MessageLevel.Warning,
                    duration=10
                )
            self._deferred_warnings.clear()

        # The properties count this task found, into the app's configuration (main thread)
        layers_options = self._config_layers_options()
        if (getattr(self, '_layer_properties_count', None) is not None
                and layers_options.get("LAYER_PROPERTIES_COUNT") != self._layer_properties_count):
            layers_options["LAYER_PROPERTIES_COUNT"] = self._layer_properties_count

        result_action = None
        message_category = MESSAGE_TASKS_CATEGORIES[self.task_action]

        if self.exception is None:
            if result is None:
                # STABILITY FIX: Use safe_emit
                if self.project_layers is not None:
                    safe_emit(self.resultingLayers, self.project_layers)

                # Task was likely canceled by user - log only, no message bar notification
                logger.info('Task completed with no result (likely canceled by user)')
            else:
                # CRITICAL: Emit signal BEFORE showing message using safe_emit
                if self.project_layers is not None:
                    logger.info(f"Emitting resultingLayers signal with {len(self.project_layers)} layers")
                    if safe_emit(self.resultingLayers, self.project_layers):
                        logger.info("resultingLayers signal emitted successfully")
                    else:
                        logger.warning("resultingLayers signal emission failed (receiver may be deleted)")

                if message_category == 'ManageLayers':
                    if self.task_action in ('add_layers', 'remove_layers'):
                        result_action = self._layers_report()
                    # Message bar notification removed - internal operation, too verbose for UX
                    logger.info(f'Layers list has been updated: {result_action}')
                elif message_category == 'ManageLayersProperties':
                    if self.layer_all_properties_flag is True:
                        if self.task_action == 'save_layer_variable':
                            result_action = f'All properties saved for {self.layer_id} layer'
                        elif self.task_action == 'remove_layer_variable':
                            result_action = f'All properties removed for {self.layer_id} layer'
                        # Message bar notification removed - internal operation, too verbose for UX
                        logger.info(f'Layers properties updated: {result_action}')
        else:
            # Error case: shown, and logged with its traceback. 2026-10-17: no longer raised:
            # an exception out of finished() reached QGIS's Python error handler (error
            # dialog), after the message above already told the user.
            iface.messageBar().pushMessage(
                message_category,
                self.tr("Exception: {0}").format(self.exception),
                Qgis.MessageLevel.Critical
            )
            logger.error(f"LayersManagementEngineTask {self.task_action} failed: {self.exception}",
                         exc_info=(type(self.exception), self.exception, self.exception.__traceback__))
