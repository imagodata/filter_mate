from qgis.core import QgsApplication, QgsProject, QgsMessageLog, Qgis
import copy
import os
import sys
import json

# Re-export get_optimization_thresholds for backward compatibility
# Function was moved to filtermate_core.optimization.config_provider in EPIC-1 Phase E7.5
try:
    from ..filtermate_core.optimization.config_provider import get_optimization_thresholds  # noqa: F401
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.optimization.config_provider import get_optimization_thresholds  # noqa: F401
from ..core.domain.project_folder import project_folder

ENV_VARS = {}

# Minimal hardcoded fallback configuration
# Used when all config files are inaccessible or corrupted
FALLBACK_CONFIG = {
    "_CONFIG_VERSION": "2.0",
    "_CONFIG_META": {
        "description": "FilterMate Fallback Configuration (in-memory)",
        "version": "2.0",
        "fallback": True
    },
    "APP": {
        "AUTO_ACTIVATE": {
            "value": False,
            "description": "Auto-activate plugin when a project with vector layers is loaded"
        },
        "USER_IDENTITY": {
            "value": "",
            "description": "Identity string stamped on new favorites (cascade: this → qgis/userName → OS user)"
        },
        "DOCKWIDGET": {
            "FEEDBACK_LEVEL": {
                "value": "normal",
                "choices": ["minimal", "normal", "verbose"],
                "description": "User feedback verbosity level"
            },
            "LANGUAGE": {
                "value": "auto",
                "description": "Interface language"
            },
            "COLORS": {
                "ACTIVE_THEME": {
                    "value": "auto",
                    "choices": ["auto", "default", "dark", "light"],
                    "description": "Color theme for UI"
                },
                "THEME_SOURCE": {
                    "value": "config",
                    "choices": ["config", "qgis", "system"],
                    "description": "Theme source"
                }
            }
        },
        "OPTIONS": {
            "REMOTE_MATERIALIZATION": {
                "max_features": {"value": 20000},
                "timeout_seconds": {"value": 90}
            },
            "SERVER_FILTER": {
                "wfs_timeout_seconds": {"value": 60},
                "timeout_seconds": {"value": 30}
            },
            "APP_SQLITE_PATH": {
                "value": "",
                "description": "Directory for SQLite databases"
            },
            "FRESH_RELOAD_FLAG": {
                "value": False,
                "description": "Force fresh reload on next startup"
            },
            # On, as in config.default.json: without them the fallback turned
            # raster and point cloud layers off.
            "RASTER": {
                "enabled": {
                    "value": True,
                    "choices": [True, False],
                    "description": "Show raster layers in the layer lists"
                }
            },
            "POINT_CLOUD": {
                "enabled": {
                    "value": True,
                    "choices": [True, False],
                    "description": "Show point cloud layers in the layer lists"
                }
            }
        }
    },
    "POSTGRESQL": {
        "FILTER": {
            "MATERIALIZED_VIEW": {
                "value": True,
                "description": "Use materialized views for filtering"
            }
        }
    },
    # Extension config namespace is populated at runtime by the
    # ExtensionRegistry from each extension's config_schema(). Keeping an
    # empty container here avoids drift with per-extension defaults.
    "EXTENSIONS": {}
}


def _get_option_value(option, default=""):
    """Extract value from a config option, handling both wrapped and raw formats.

    Wrapped format: {"value": "...", "description": "..."}
    Raw format (legacy): "..." or False etc.

    Args:
        option: The config option (dict with 'value' key, or raw value)
        default: Default value if option is None

    Returns:
        The extracted value
    """
    if option is None:
        return default
    if isinstance(option, dict) and 'value' in option:
        return option['value']
    return option


_FALSE_STRINGS = frozenset({'false', '0', 'no', 'off', ''})
_TRUE_STRINGS = frozenset({'true', '1', 'yes', 'on'})


def _get_option_bool(option, default=False):
    """Boolean value of a config option, tolerant of a hand-edited config.json.

    ``bool("false")`` is True: "false", "0", "no", "off" and "" (any case)
    read as False, "true", "1", "yes", "on" as True; another string, or no
    value, gives ``default``.
    """
    value = _get_option_value(option, default)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _FALSE_STRINGS:
            return False
        if text in _TRUE_STRINGS:
            return True
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def _get_option_int(option, default=0):
    """Integer value of a config option: 4000000, "4000000" or 4e6 are read,
    anything else (text, a boolean, no value) gives ``default``."""
    value = _get_option_value(option, default)
    if isinstance(value, bool) or value is None:
        return int(default)
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError, OverflowError):
            return int(default)


def _set_option_value(options_dict, key, new_value):
    """Set value in a config option, handling both wrapped and raw formats.

    Args:
        options_dict: The parent dict containing the option
        key: The option key
        new_value: The new value to set
    """
    option = options_dict.get(key)
    if isinstance(option, dict) and 'value' in option:
        option['value'] = new_value
    else:
        options_dict[key] = new_value


# Schema-owned metadata fields that must follow the reference (template /
# extension schema), not the user's frozen copy. ``value`` is intentionally
# excluded — that is the user's data and is preserved across migrations.
_METADATA_KEYS = frozenset({
    "description",
    "choices",
    "available_translations",  # the names of the choices of LANGUAGE: as many as there are, or none is shown
    "min",
    "max",
    "applies_to",
    "names",
    "_hidden",
    "_display_name",
})


def _sync_metadata(user, ref):
    """Overlay schema-owned metadata fields from ``ref`` into ``user``.

    ``merge()`` only adds keys missing from ``user`` — it never refreshes
    metadata on keys the user already has. So when a developer updates a
    description / choices / _hidden flag in ``config.default.json`` (or in
    an extension's ``config_schema()``), the user's copy keeps the stale
    text and the Configuration panel displays out-of-date tooltips,
    visibilities, and dropdown options.

    This function recurses through ``ref``, copying every metadata field
    listed in ``_METADATA_KEYS`` into ``user`` while leaving ``value`` (and
    any user-only fields) untouched. Recursion stops at ``value`` because
    its content is user data, not config structure.

    Args:
        user: The dict to refresh in place.
        ref: The schema/template dict (read-only).

    Returns:
        bool: True if any metadata field was updated.
    """
    if not (isinstance(user, dict) and isinstance(ref, dict)):
        return False
    dirty = False
    for key, ref_val in ref.items():
        if key == "value":
            continue
        if key in _METADATA_KEYS:
            if user.get(key) != ref_val:
                user[key] = ref_val
                dirty = True
            continue
        if isinstance(ref_val, dict) and isinstance(user.get(key), dict):
            if _sync_metadata(user[key], ref_val):
                dirty = True
    return dirty


# The buttons of the margin of the panels chosen for every panel of a kind of layer were kept in the settings of QGIS
# (``filter_mate/panels/margin/<kind>``) before ``APP.DOCKWIDGET.MARGIN_TOOLS`` held them (18/12/2026).
# ``_migrate_config`` moves them, once, when the configuration has no ``MARGIN_TOOLS_MOVED`` marker yet.
MARGIN_MOVED = "MARGIN_TOOLS_MOVED"
_MARGIN_SETTINGS_KEY = "filter_mate/panels/margin/{kind}"
# The keys of the settings of QGIS ``_migrate_config`` read and that config.json does not hold on disk yet: they are
# removed by ``_forget_moved_margin_settings`` once a write of config.json succeeded, never before.
_margin_keys_to_clear = set()


def _margin_settings():
    """The settings of QGIS (replaced by the tests)."""
    from qgis.core import QgsSettings
    return QgsSettings()


def _margin_setting_keys():
    from ..core.modules import margin_tools
    return {kind: _MARGIN_SETTINGS_KEY.format(kind=kind) for kind in margin_tools.KINDS}


def _remove_margin_settings(keys):
    """The keys of the settings of QGIS forgotten; what cannot be is left for the next start."""
    try:
        settings = _margin_settings()
        for key in keys:
            settings.remove(key)
    except Exception as error:  # noqa: BLE001 - the settings of QGIS are not worth a start
        import logging
        logging.getLogger("FilterMate.Config").debug("Settings of QGIS not cleared: %s", error)


def _forget_moved_margin_settings():
    """Call it once config.json, with the choices ``_migrate_config`` moved into it, was written."""
    keys = set(_margin_keys_to_clear)
    _margin_keys_to_clear.clear()
    if keys:
        _remove_margin_settings(keys)


def _read_margin_settings():
    """The choice kept in the settings of QGIS for each kind: ``{kind: names hidden, as text}``. A value that is not
    readable, or hides no button, is none. The keys read are noted in ``_margin_keys_to_clear``."""
    import logging
    from ..core.modules import margin_tools
    found = {}
    try:
        settings = _margin_settings()
        for kind, key in _margin_setting_keys().items():
            raw = settings.value(key, "", type=str) or ""
            if not isinstance(raw, str) or not raw:
                continue
            _margin_keys_to_clear.add(key)
            try:
                text = margin_tools.text_of_choice(kind, margin_tools.clean(json.loads(raw)))
            except ValueError:
                logging.getLogger("FilterMate.Config").debug(
                    "The buttons of the margins of %s kept in the settings of QGIS were dropped", kind, exc_info=True)
                continue
            if text:
                found[kind] = text
    except Exception as error:  # noqa: BLE001 - the settings of QGIS are not worth a start
        logging.getLogger("FilterMate.Config").debug("Settings of QGIS not read: %s", error)
    return found


def _migrate_config(config_data, default_data):
    """Migrate user config to latest structure.

    Merges new keys from default, refreshes schema-owned metadata,
    adds _hidden/_display_name metadata, and removes deprecated
    sections. Safe to call on already-migrated configs.

    Args:
        config_data: User's current config dict (modified in place)
        default_data: Default config dict (read-only reference)

    Returns:
        True if any changes were made, False otherwise
    """
    dirty = False

    # 0) FilterMate 5: raster and point cloud layers are on by default. A config
    # written before 5.0 (no RASTER section yet) still holds the off default of
    # the 4.x experimental point cloud flag: turn it on once. Afterwards the
    # RASTER section exists and the Configuration panel decides.
    def _options(data):
        app_section = data.get("APP") if isinstance(data, dict) else None
        return app_section.get("OPTIONS") if isinstance(app_section, dict) else None

    user_options, default_options = _options(config_data), _options(default_data)
    if (isinstance(user_options, dict) and isinstance(default_options, dict)
            and "RASTER" in default_options and "RASTER" not in user_options):
        point_cloud = user_options.get("POINT_CLOUD")
        if isinstance(point_cloud, dict):
            enabled = point_cloud.get("enabled")
            if isinstance(enabled, dict) and enabled.get("value") is False:
                enabled["value"] = True
                dirty = True
            elif enabled is False:
                point_cloud["enabled"] = True
                dirty = True

    # 0b) FilterMate 5.0.4: the AGENT section is on by default. A configuration written while it was
    # off by default holds that off value without the marker: turn it on once. The merge below adds
    # the marker, so a user who turns the section off afterwards keeps it off.
    user_agent = user_options.get("AGENT") if isinstance(user_options, dict) else None
    default_agent = default_options.get("AGENT") if isinstance(default_options, dict) else None
    if (isinstance(user_agent, dict) and isinstance(default_agent, dict)
            and "shown_by_default" in default_agent and "shown_by_default" not in user_agent):
        enabled = user_agent.get("enabled")
        if isinstance(enabled, dict) and enabled.get("value") is False:
            enabled["value"] = True
            dirty = True
        elif enabled is False:
            user_agent["enabled"] = True
            dirty = True

    # 0c) The rows of FILTERING and EXPORTING spread over the height of their section by default again
    # (SECTION_HEIGHT = fill, as until 5.1.1). 'fit' was the default from 18 to 19 November 2026 (5.1.2), and
    # the merge below wrote it into every configuration loaded meanwhile, chosen or not: it is put back to
    # 'fill' once. The merge then adds the marker, so a 'fit' the user chooses afterwards is kept.
    def _dockwidget(data):
        app_section = data.get("APP") if isinstance(data, dict) else None
        return app_section.get("DOCKWIDGET") if isinstance(app_section, dict) else None

    user_dock, default_dock = _dockwidget(config_data), _dockwidget(default_data)
    if (isinstance(user_dock, dict) and isinstance(default_dock, dict)
            and "SECTION_HEIGHT_FILL_BY_DEFAULT" in default_dock
            and "SECTION_HEIGHT_FILL_BY_DEFAULT" not in user_dock):
        height = user_dock.get("SECTION_HEIGHT")
        if isinstance(height, dict) and str(height.get("value")).strip().lower() == "fit":
            height["value"] = "fill"
            dirty = True
        elif isinstance(height, str) and height.strip().lower() == "fit":
            user_dock["SECTION_HEIGHT"] = "fill"
            dirty = True

    # 0d) The rails of EXPLORING show the same number of tools for the three kinds of layer by default (five
    # and More tools). A configuration written while every tool was shown by default holds an empty list,
    # chosen or not, and its raster and point cloud rails are longer than the vector one: an empty list takes
    # the default once. A list that names a tool is a choice and is kept. The merge below adds the marker, so
    # a list the user empties afterwards (every tool shown) is kept too.
    if (isinstance(user_dock, dict) and isinstance(default_dock, dict)
            and "EXPLORING_TOOLS_EQUAL_BY_DEFAULT" in default_dock
            and "EXPLORING_TOOLS_EQUAL_BY_DEFAULT" not in user_dock):
        user_tools, default_tools = user_dock.get("EXPLORING_TOOLS"), default_dock.get("EXPLORING_TOOLS")
        if isinstance(user_tools, dict) and isinstance(default_tools, dict):
            for key, reference in default_tools.items():
                wanted = reference.get("value") if isinstance(reference, dict) else None
                if not key.endswith("_hidden") or not isinstance(wanted, str) or not wanted.strip():
                    continue
                leaf = user_tools.get(key)
                if isinstance(leaf, dict) and isinstance(leaf.get("value"), str) and not leaf["value"].strip():
                    leaf["value"] = wanted
                    dirty = True
                elif isinstance(leaf, str) and not leaf.strip():
                    user_tools[key] = wanted
                    dirty = True

    # 0e) The buttons of the margin of the panels, chosen for every panel of a kind of layer, were kept in the settings
    # of QGIS: moved here once. The merge below adds the marker, so a configuration that has it (read again, or shared
    # with another profile of QGIS that moved its own) never reads them: their keys are only removed. Removed after
    # config.json is written (``_forget_moved_margin_settings``): the marker is on disk or the start recommences.
    user_app = config_data.get("APP") if isinstance(config_data, dict) else None
    if (isinstance(default_dock, dict) and MARGIN_MOVED in default_dock and isinstance(user_app, dict)
            and (user_dock is None or isinstance(user_dock, dict))):
        if user_dock is not None and MARGIN_MOVED in user_dock:
            _remove_margin_settings(_margin_setting_keys().values())
        else:
            from ..core.modules import margin_tools
            for kind, text in _read_margin_settings().items():
                tools = user_app.setdefault("DOCKWIDGET", {}).setdefault("MARGIN_TOOLS", {})
                name = margin_tools.SETTING_PATHS[kind].rsplit(".", 1)[1]
                leaf = tools.get(name)
                held = leaf.get("value") if isinstance(leaf, dict) else leaf
                if margin_tools.hidden_names(kind, held):
                    continue  # a choice already there is never replaced
                if isinstance(leaf, dict):
                    leaf["value"] = text
                else:
                    tools[name] = {"value": text}
                dirty = True

    # 1) Merge new keys from default into user config (recursive, non-destructive)
    if _merge_missing_keys(config_data, default_data):
        dirty = True

    # 1b) Refresh schema-owned metadata (description, choices, _hidden, …) so
    # the Configuration panel reflects the current template, not whatever
    # text the user's frozen copy still carries from an older release.
    if _sync_metadata(config_data, default_data):
        dirty = True

    def _section(parent, key):
        value = parent.get(key) if isinstance(parent, dict) else None
        return value if isinstance(value, dict) else {}

    app = _section(config_data, "APP")
    dockwidget = _section(app, "DOCKWIDGET")
    options = _section(app, "OPTIONS")
    colors = _section(dockwidget, "COLORS")

    # 2) Add _hidden metadata where missing
    hidden_targets = {
        # (parent_dict, key) → must have _hidden: True in value dict
        "CONFIG_META": (config_data, "_CONFIG_META"),
        "PushButton": (dockwidget, "PushButton"),
        "CURRENT_PROJECT": (config_data, "CURRENT_PROJECT"),
    }
    # OPTIONS entries that should be hidden
    for key in ("DISCORD_INVITE", "GITHUB_PAGE", "GITHUB_REPOSITORY",
                "QGIS_PLUGIN_REPOSITORY", "APP_SQLITE_PATH", "FRESH_RELOAD_FLAG"):
        hidden_targets[f"OPTIONS.{key}"] = (options, key)

    for label, (parent, key) in hidden_targets.items():
        val = parent.get(key)
        if isinstance(val, dict):
            if val.get("_hidden") is not True:
                val["_hidden"] = True
                dirty = True
        elif key in parent:
            # Convert raw value (str, bool, etc.) to wrapped dict with _hidden
            parent[key] = {"_hidden": True, "value": val}
            dirty = True

    # 3) Add _display_name where missing
    display_names = {
        # (dict_ref, expected_display_name)
        "APP": (app, "Settings"),
        "DOCKWIDGET": (dockwidget, "Interface"),
        "COLORS": (colors, "Appearance"),
        "OPTIONS": (options, "Performance"),
    }
    for label, (d, name) in display_names.items():
        if isinstance(d, dict) and d.get("_display_name") != name:
            d["_display_name"] = name
            dirty = True

    # 4) Remove deprecated PERFORMANCE section (unused, duplicates OPTIMIZATION_THRESHOLDS)
    if "PERFORMANCE" in options:
        del options["PERFORMANCE"]
        dirty = True

    # 5) Remove orphan COLORS entries (BACKGROUND/FONT/ACCENT outside THEMES)
    for orphan_key in ("BACKGROUND", "FONT", "ACCENT"):
        if orphan_key in colors:
            del colors[orphan_key]
            dirty = True

    # 6) EXTENSIONS root: strip legacy placeholder metadata that older
    # releases injected when the section was empty. The registry now
    # seeds real extension namespaces (qfieldcloud, favorites_sharing,
    # …) under EXTENSIONS, so the root must be visible in the
    # Configuration panel — `_hidden: true` from older defaults would
    # collapse the whole branch. The root-level `description` field
    # rendered as a confusing string child once the parent unhid; keep
    # the user-facing label only.
    extensions = config_data.get("EXTENSIONS")
    if isinstance(extensions, dict):
        if extensions.pop("_hidden", None) is not None:
            dirty = True
        if "description" in extensions and not isinstance(extensions["description"], dict):
            del extensions["description"]
            dirty = True
        if extensions.get("_display_name") != "Extensions":
            extensions["_display_name"] = "Extensions"
            dirty = True

    # 7) AUTO_OPTIMIZATION.enabled / auto_centroid_for_distant: nothing reads them since the
    # auto-optimization confirmation flow was removed (the dock keeps its own per-project switches).
    auto_optimization = _section(options, "AUTO_OPTIMIZATION")
    for dead_key in ("enabled", "auto_centroid_for_distant"):
        if dead_key in auto_optimization:
            del auto_optimization[dead_key]
            dirty = True

    # 8) CROSS_FILTER.raster_selection_max_pixels (a grid of 4 million cells over the whole
    # raster) gave way to raster_source_max_pixels (pixels read at the native resolution) on
    # 2026-10-18. Not the same quantity: the old value is dropped, never carried over.
    cross_filter = _section(options, "CROSS_FILTER")
    if "raster_selection_max_pixels" in cross_filter:
        del cross_filter["raster_selection_max_pixels"]
        dirty = True

    return dirty


def get_fallback_config():
    """
    Return a deep copy of the fallback configuration.

    This is used when all configuration files fail to load.
    The plugin will continue to work with minimal/default settings.

    Returns:
        dict: A copy of FALLBACK_CONFIG
    """
    import copy
    return copy.deepcopy(FALLBACK_CONFIG)


def _merge_missing_keys(a, b):
    """Recursively add keys present in ``b`` but missing from ``a``.

    Existing keys in ``a`` are never overwritten; nested dicts are merged
    in place. Added subtrees are deep-copied so ``a`` never aliases ``b``.

    Args:
        a: Destination dict (modified in place).
        b: Reference dict (read-only).

    Returns:
        bool: True if at least one key was added to ``a``.
    """
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return False
    added = False
    for key, ref_val in b.items():
        if key not in a:
            a[key] = copy.deepcopy(ref_val)
            added = True
        elif isinstance(a[key], dict) and isinstance(ref_val, dict):
            if _merge_missing_keys(a[key], ref_val):
                added = True
    return added


def merge(a, b, path=None):
    "merges b into a"
    if path is None: path = []
    for key in b:
        if key in a:
            if isinstance(a[key], dict) and isinstance(b[key], dict):
                merge(a[key], b[key], path + [str(key)])
            elif a[key] == b[key]:
                pass  # same leaf value

        else:
            a[key] = b[key]
    return a


def get_config_json_path():
    """Path of the active config.json, without writing anything.

    ENV_VARS["CONFIG_JSON_PATH"] once init_env_vars() ran; before that (the
    plugin constructor reads the forced language there), the path
    init_env_vars() will settle on: config.json in the FilterMate folder of
    the QGIS profile, or in the folder its APP.OPTIONS.APP_SQLITE_PATH names
    (e.g. a QGIS 4 profile sharing the QGIS 3 FilterMate folder). The
    Configuration tab saves there; reading the profile copy instead brought
    back a stale language at every start. The copy in the plugin folder is
    only a fallback.
    """
    path = ENV_VARS.get("CONFIG_JSON_PATH")
    if path:
        return path
    profile_json = get_profile_config_json_path()
    configured = _configured_config_directory(profile_json)
    return os.path.join(configured, 'config.json') if configured else profile_json


def get_profile_config_json_path():
    """config.json in the FilterMate folder of the QGIS profile: the active one, unless it names another folder
    (get_config_json_path). Nothing is written."""
    settings_path = QgsApplication.qgisSettingsDirPath().rstrip(os.sep).rstrip('/')
    return os.path.join(os.path.normpath(os.path.join(settings_path, 'FilterMate')), 'config.json')


def _configured_config_directory(config_json_path):
    """Folder named by APP.OPTIONS.APP_SQLITE_PATH in config_json_path, if init_env_vars() would use it.

    Same test as init_env_vars(): its parent folder exists and is writable.
    None when the file is missing or unreadable, or the option is empty or unusable.
    """
    try:
        with open(config_json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        app = data.get("APP") if isinstance(data.get("APP"), dict) else data.get("app")
        value = _get_option_value(app.get("OPTIONS", {}).get("APP_SQLITE_PATH"), "")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(value, str) or not value:
        return None
    configured = os.path.normpath(value)
    parent = os.path.dirname(configured)
    if parent and os.path.exists(parent) and os.access(parent, os.W_OK):
        return configured
    return None


def _write_config_json(path, data):
    """Write config.json atomically (temp file + replace), UTF-8.

    A crash or a full disk in the middle of ``open(path, 'w')`` left a
    truncated file that the next start replaced with the defaults.
    """
    try:
        # Imported here: infrastructure.utils imports this module at load time
        from ..infrastructure.utils.atomic_io import atomic_json_write
    except ImportError as error:
        QgsMessageLog.logMessage(
            f"FilterMate: atomic helper unavailable ({error}); config.json written with a local temp file",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )
        import tempfile
        text = json.dumps(data, indent=4, ensure_ascii=False)
        fd, tmp_path = tempfile.mkstemp(prefix=".fm_", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as outfile:
                outfile.write(text)
            os.replace(tmp_path, path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return
    atomic_json_write(path, data, indent=4)


def _keep_unreadable_config(path, reason):
    """Copy a config.json that cannot be used before the defaults replace it.

    Args:
        path: The config.json that failed to load.
        reason: Why (shown in the QGIS message log).
    """
    try:
        from ..infrastructure.utils.atomic_io import backup_corrupt_file
    except ImportError as error:
        QgsMessageLog.logMessage(
            f"FilterMate: {path} cannot be used ({reason}) and could not be kept ({error}); "
            "default settings are used.",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )
        return
    backup = backup_corrupt_file(path)
    if backup:
        QgsMessageLog.logMessage(
            f"FilterMate: {path} cannot be used ({reason}). Your file was kept as {backup}; "
            "default settings are used.",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )


def load_migrated_config(path, default_path=None):
    """Read a config.json and bring it to the structure of config.default.json.

    Every config.json FilterMate reads goes through :func:`_migrate_config`:
    a file left by an older version has no ``APP.OPTIONS.RASTER`` /
    ``POINT_CLOUD`` section, and an absent section reads as "off" (2026-10-18:
    the rasters and point clouds of a project were then never registered).
    The migrated file is written back.

    Args:
        path: The config.json to read.
        default_path: config.default.json (the one next to this module when None).

    Returns:
        dict: The migrated configuration, or None when ``path`` is unreadable
        or has no APP section.
    """
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not (isinstance(data, dict) and ("APP" in data or "app" in data)):
        return None
    try:
        with open(default_path or os.path.join(os.path.dirname(__file__), 'config.default.json'),
                  'r', encoding='utf-8') as f:
            default_data = json.load(f)
        if _migrate_config(data, default_data):
            _write_config_json(path, data)
            _forget_moved_margin_settings()  # kept in config.json now
    except (OSError, ValueError, TypeError, AttributeError) as error:
        QgsMessageLog.logMessage(
            f"FilterMate: {path} not migrated: {error}",
            "FilterMate",
            Qgis.MessageLevel.Info
        )
    return data


def init_env_vars():
    """
    Initialize environment variables and configuration paths.

    Now reads config.json from PLUGIN_CONFIG_DIRECTORY (same as SQLite database)
    instead of the plugin directory. If config.json doesn't exist there,
    copies config.default.json from the plugin directory.

    Automatically detects and migrates/resets obsolete configurations.
    """
    from qgis.core import QgsMessageLog

    PROJECT = QgsProject.instance()
    PLATFORM = sys.platform

    # Plugin directory (where config.default.json is located)
    DIR_CONFIG = os.path.normpath(os.path.dirname(__file__))
    # An unsaved project has no folder: Desktop (Windows) / home (core.domain.project_folder)
    PATH_ABSOLUTE_PROJECT = project_folder(PROJECT.readPath("./"), windows=PLATFORM.startswith('win'))

    QGIS_SETTINGS_PATH = QgsApplication.qgisSettingsDirPath()
    # Remove trailing separator if present
    QGIS_SETTINGS_PATH = QGIS_SETTINGS_PATH.rstrip(os.sep).rstrip('/')

    # Start with default PLUGIN_CONFIG_DIRECTORY
    PLUGIN_CONFIG_DIRECTORY = os.path.normpath(os.path.join(QGIS_SETTINGS_PATH, 'FilterMate'))

    # Create the plugin config directory if it doesn't exist
    if not os.path.isdir(PLUGIN_CONFIG_DIRECTORY):
        try:
            os.makedirs(PLUGIN_CONFIG_DIRECTORY, exist_ok=True)
            QgsMessageLog.logMessage(
                f"Created plugin config directory: {PLUGIN_CONFIG_DIRECTORY}",
                "FilterMate",
                Qgis.MessageLevel.Info
            )
        except OSError as error:
            QgsMessageLog.logMessage(
                f"Could not create config directory {PLUGIN_CONFIG_DIRECTORY}: {error}",
                "FilterMate",
                Qgis.MessageLevel.Critical
            )

    # Path to config.json in PLUGIN_CONFIG_DIRECTORY
    config_json_path = os.path.join(PLUGIN_CONFIG_DIRECTORY, 'config.json')
    config_default_path = os.path.join(DIR_CONFIG, 'config.default.json')

    # If config.json doesn't exist in PLUGIN_CONFIG_DIRECTORY, copy default first
    if not os.path.exists(config_json_path):
        try:
            import shutil
            shutil.copy2(config_default_path, config_json_path)
            QgsMessageLog.logMessage(
                "FilterMate: Configuration created with default values",
                "FilterMate",
                Qgis.MessageLevel.Info
            )
        except Exception as e:
            QgsMessageLog.logMessage(
                f"FilterMate: Cannot copy default configuration: {e}",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )
            # Fallback: use config.json from plugin directory
            config_json_path = os.path.join(DIR_CONFIG, 'config.json')

    # Load configuration
    CONFIG_DATA = None
    using_fallback = False

    try:
        with open(config_json_path, 'r', encoding='utf-8') as f:
            CONFIG_DATA = json.load(f)

        # v4.0.7: Validate configuration after loading
        try:
            from .config_validator import validate_and_log
            validate_and_log(CONFIG_DATA, DIR_CONFIG)
        except ImportError:
            pass  # Validator not available, skip validation
        except Exception as validation_error:
            QgsMessageLog.logMessage(
                f"FilterMate: Configuration validation skipped: {validation_error}",
                "FilterMate",
                Qgis.MessageLevel.Info
            )

        # v4.7: Migrate config structure (add _hidden, _display_name, remove dead sections)
        try:
            with open(config_default_path, 'r', encoding='utf-8') as f:
                default_data = json.load(f)
            if _migrate_config(CONFIG_DATA, default_data):
                _write_config_json(config_json_path, CONFIG_DATA)
                _forget_moved_margin_settings()  # kept in config.json now
                QgsMessageLog.logMessage(
                    "FilterMate: Configuration migrated to latest structure",
                    "FilterMate",
                    Qgis.MessageLevel.Info
                )
        except Exception as mig_err:
            QgsMessageLog.logMessage(
                f"FilterMate: Config migration skipped: {mig_err}",
                "FilterMate",
                Qgis.MessageLevel.Info
            )

    except Exception as e:
        QgsMessageLog.logMessage(
            f"Failed to load config from {config_json_path}: {e}",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )
        # The defaults below are written over this file by the next save: keep a copy
        _keep_unreadable_config(config_json_path, str(e))
        # Try to load default config as second option
        try:
            with open(config_default_path, 'r', encoding='utf-8') as f:
                CONFIG_DATA = json.load(f)
            QgsMessageLog.logMessage(
                "FilterMate: Loaded default configuration file",
                "FilterMate",
                Qgis.MessageLevel.Info
            )
        except Exception as e2:
            QgsMessageLog.logMessage(
                f"Failed to load default config: {e2}. Using in-memory fallback configuration.",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )
            # Ultimate fallback: use hardcoded minimal config
            CONFIG_DATA = get_fallback_config()
            using_fallback = True

    # Validate that CONFIG_DATA has the expected structure
    # Support both uppercase (config.default.json) and lowercase (migrated config.json) keys
    has_app_config = isinstance(CONFIG_DATA, dict) and ("APP" in CONFIG_DATA or "app" in CONFIG_DATA)
    if not has_app_config:
        QgsMessageLog.logMessage(
            "FilterMate: Invalid configuration detected, using fallback configuration",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )
        # Use hardcoded fallback instead of raising
        _keep_unreadable_config(config_json_path, "no APP section")
        CONFIG_DATA = get_fallback_config()
        using_fallback = True

        # Try to write fallback to disk for next time
        try:
            _write_config_json(config_json_path, CONFIG_DATA)
            QgsMessageLog.logMessage(
                f"FilterMate: Fallback configuration saved: {config_json_path}",
                "FilterMate",
                Qgis.MessageLevel.Info
            )
        except Exception as e:
            QgsMessageLog.logMessage(
                f"FilterMate: Cannot save fallback configuration: {e}",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )

    # Log if using fallback configuration
    if using_fallback:
        QgsMessageLog.logMessage(
            "FilterMate: Plugin started with fallback configuration. "
            "Some settings may be reset to default values.",
            "FilterMate",
            Qgis.MessageLevel.Warning
        )

    # Ensure OPTIONS exists in APP (support both uppercase and lowercase keys)
    app_key = "APP" if "APP" in CONFIG_DATA else "app"
    if app_key not in CONFIG_DATA:
        CONFIG_DATA[app_key] = {}
    if "OPTIONS" not in CONFIG_DATA.get(app_key, {}):
        CONFIG_DATA[app_key]["OPTIONS"] = {
            "APP_SQLITE_PATH": {"value": "", "description": "Directory for SQLite databases"},
            "FRESH_RELOAD_FLAG": {"value": False, "description": "Force fresh reload on next startup"}
        }

    # Validate APP_SQLITE_PATH from config
    app_sqlite_path = _get_option_value(
        CONFIG_DATA.get(app_key, {}).get("OPTIONS", {}).get("APP_SQLITE_PATH"), ""
    )
    if app_sqlite_path != '':
        configured_path = os.path.normpath(app_sqlite_path)

        # Validate that parent directories exist and are accessible
        parent_dir = os.path.dirname(configured_path)
        path_is_valid = False

        if parent_dir and os.path.exists(parent_dir):
            # Check if parent directory is accessible
            try:
                if os.access(parent_dir, os.W_OK):
                    path_is_valid = True
                else:
                    QgsMessageLog.logMessage(
                        f"Configured path parent directory is not writable: {parent_dir}. Using default profile.",
                        "FilterMate",
                        Qgis.MessageLevel.Warning
                    )
            except Exception as e:
                QgsMessageLog.logMessage(
                    f"Cannot access configured path: {configured_path}. Error: {e}. Using default profile.",
                    "FilterMate",
                    Qgis.MessageLevel.Warning
                )
        else:
            QgsMessageLog.logMessage(
                f"Configured path parent directory does not exist: {parent_dir}. Using default profile.",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )

        config_dirty = False
        if path_is_valid:
            PLUGIN_CONFIG_DIRECTORY = configured_path
            # Update config_json_path if directory changed
            redirected_path = os.path.join(PLUGIN_CONFIG_DIRECTORY, 'config.json')
            if os.path.normcase(os.path.normpath(redirected_path)) != os.path.normcase(os.path.normpath(config_json_path)):
                config_json_path = redirected_path
                # 2026-10-18: the Configuration tab reloads and saves this file, not the one read
                # above (a QGIS 4 profile pointing at the QGIS 3 one): it is the configuration,
                # migrated like the first one. Until then its missing RASTER / POINT_CLOUD
                # sections turned both layer kinds off one second after start.
                redirected_data = load_migrated_config(config_json_path, config_default_path)
                if redirected_data is not None:
                    CONFIG_DATA = redirected_data
                    app_key = "APP" if "APP" in CONFIG_DATA else "app"
                    CONFIG_DATA[app_key].setdefault("OPTIONS", {})
                else:
                    if os.path.exists(config_json_path):
                        _keep_unreadable_config(config_json_path, "unreadable or no APP section")
                    config_dirty = True  # the configuration read above becomes this file
    else:
        config_dirty = False

    # Auto-migrate sducournau → imagodata URLs (v4.5.1 org migration)
    options = CONFIG_DATA.get(app_key, {}).get("OPTIONS", {})

    # Passwords an older version saved here (the URI of a PostgreSQL layer): mask them once
    try:
        from ..infrastructure.logging.redaction import scrub_secrets_in_place
        scrubbed = scrub_secrets_in_place(CONFIG_DATA)
    except ImportError:
        scrubbed = 0
    if scrubbed:
        config_dirty = True
        QgsMessageLog.logMessage(
            f"FilterMate: masked {scrubbed} saved connection password(s) in {config_json_path}",
            "FilterMate",
            Qgis.MessageLevel.Info
        )
    for key in ("GITHUB_PAGE", "GITHUB_REPOSITORY", "DISCORD_INVITE", "QGIS_PLUGIN_REPOSITORY"):
        val = _get_option_value(options.get(key), "")
        if "sducournau" in val:
            _set_option_value(options, key, val.replace("sducournau", "imagodata"))
            config_dirty = True
    github_page_val = _get_option_value(options.get("GITHUB_PAGE"), "")
    # Nothing, or the former site, the default up to 5.1.4 (2026-12-27). Any other address is the user's own: one that did
    # not end with index.html was replaced at every start (2026-12-28).
    if not github_page_val or "imagodata.github.io/filter_mate" in github_page_val:
        _set_option_value(options, "GITHUB_PAGE", "https://www.filtermate.cloud/index.html")
        config_dirty = True

    # Update APP_SQLITE_PATH in config if needed
    current_sqlite_path = _get_option_value(
        CONFIG_DATA.get(app_key, {}).get("OPTIONS", {}).get("APP_SQLITE_PATH"), ""
    )
    if current_sqlite_path != PLUGIN_CONFIG_DIRECTORY:
        _set_option_value(CONFIG_DATA[app_key]["OPTIONS"], "APP_SQLITE_PATH", PLUGIN_CONFIG_DIRECTORY)
        config_dirty = True

    if config_dirty:
        try:
            _write_config_json(config_json_path, CONFIG_DATA)
            _forget_moved_margin_settings()  # a migration whose first write failed: kept in config.json now
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Could not update config.json: {e}",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )

    global ENV_VARS
    ENV_VARS["PROJECT"] = PROJECT
    ENV_VARS["PLATFORM"] = PLATFORM
    ENV_VARS["DIR_CONFIG"] = DIR_CONFIG
    ENV_VARS["PATH_ABSOLUTE_PROJECT"] = PATH_ABSOLUTE_PROJECT
    ENV_VARS["CONFIG_DATA"] = CONFIG_DATA
    ENV_VARS["QGIS_SETTINGS_PATH"] = QGIS_SETTINGS_PATH
    ENV_VARS["PLUGIN_CONFIG_DIRECTORY"] = PLUGIN_CONFIG_DIRECTORY
    ENV_VARS["CONFIG_JSON_PATH"] = config_json_path  # Store active config path


def reset_config_to_default():
    """
    Reset configuration to default by copying config.default.json
    to the active config location (PLUGIN_CONFIG_DIRECTORY/config.json).

    Use this when reinitializing the config and SQLite database.

    Returns:
        bool: True if reset successful, False otherwise
    """
    try:
        import shutil

        if "DIR_CONFIG" not in ENV_VARS or "CONFIG_JSON_PATH" not in ENV_VARS:
            QgsMessageLog.logMessage(
                "Environment variables not initialized. Call init_env_vars() first.",
                "FilterMate",
                Qgis.MessageLevel.Critical
            )
            return False

        config_default_path = os.path.join(ENV_VARS["DIR_CONFIG"], 'config.default.json')
        config_json_path = ENV_VARS["CONFIG_JSON_PATH"]

        # Backup existing config if it exists
        if os.path.exists(config_json_path):
            backup_path = config_json_path + '.backup'
            shutil.copy2(config_json_path, backup_path)
            QgsMessageLog.logMessage(
                f"Backed up existing config to: {backup_path}",
                "FilterMate",
                Qgis.MessageLevel.Info
            )

        # Copy default config
        shutil.copy2(config_default_path, config_json_path)

        # Reload config
        with open(config_json_path, 'r', encoding='utf-8') as f:
            ENV_VARS["CONFIG_DATA"] = json.load(f)

        QgsMessageLog.logMessage(
            f"Configuration reset to default: {config_json_path}",
            "FilterMate",
            Qgis.MessageLevel.Info
        )

        return True

    except Exception as e:
        QgsMessageLog.logMessage(
            f"Failed to reset configuration: {e}",
            "FilterMate",
            Qgis.MessageLevel.Critical
        )
        return False


def reload_config():
    """
    Reload configuration from config.json file.

    Use this to apply configuration changes without restarting QGIS.
    Updates ENV_VARS['CONFIG_DATA'] with latest values from disk.

    If environment variables are not initialized, calls init_env_vars() first.

    FIX 2026-04-27: previously did ``ENV_VARS["CONFIG_DATA"] = new_config``
    which orphans every reference held elsewhere (``app.CONFIG_DATA``,
    ``dockwidget.CONFIG_DATA``, the extension registry's seed mutations).
    The next persist write would then drop in-memory seeded keys
    (e.g. ``EXTENSIONS.favorites_sharing``) because they only existed on
    the orphaned dict. Same anti-pattern that the registry's
    ``_persist_config`` had to fix on 2026-04-23. We now mutate in place:
    clear + update the existing dict so live references see the new state.

    Returns:
        bool: True if reload successful, False otherwise
    """
    global ENV_VARS

    try:
        config_json_path = ENV_VARS.get("CONFIG_JSON_PATH")

        # If CONFIG_JSON_PATH not set, initialize environment first
        if not config_json_path:
            init_env_vars()
            config_json_path = ENV_VARS.get("CONFIG_JSON_PATH")

        if not config_json_path or not os.path.exists(config_json_path):
            QgsMessageLog.logMessage(
                f"Config file not found: {config_json_path}",
                "FilterMate",
                Qgis.MessageLevel.Warning
            )
            return False

        with open(config_json_path, 'r', encoding='utf-8') as f:
            new_config = json.load(f)

        live = ENV_VARS.get("CONFIG_DATA")
        if isinstance(live, dict):
            # Mutate in place: clear + repopulate so every holder of the
            # live reference (app.CONFIG_DATA, dockwidget.CONFIG_DATA,
            # registry-seeded EXTENSIONS sub-dicts) sees the new state
            # without losing pre-existing in-memory mutations that the
            # registry just seeded but hasn't persisted yet.
            existing_extensions = live.get("EXTENSIONS")
            live.clear()
            live.update(new_config)
            # Preserve any extension keys the registry just seeded which
            # haven't reached disk yet — disk wins for keys both sides
            # have, but in-memory-only keys survive the reload.
            if isinstance(existing_extensions, dict):
                merged = dict(live.get("EXTENSIONS", {}) or {})
                for ext_id, slice_data in existing_extensions.items():
                    if ext_id not in merged:
                        merged[ext_id] = slice_data
                live["EXTENSIONS"] = merged
        else:
            ENV_VARS["CONFIG_DATA"] = new_config

        QgsMessageLog.logMessage(
            f"Configuration reloaded from: {config_json_path}",
            "FilterMate",
            Qgis.MessageLevel.Info  # DEBUG
        )

        return True

    except Exception as e:
        QgsMessageLog.logMessage(
            f"Failed to reload configuration: {e}",
            "FilterMate",
            Qgis.MessageLevel.Critical
        )
        return False
