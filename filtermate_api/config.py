"""The export folder of the agent, and the QGIS profile it must stay out of.

Kept apart from the configuration of the plugin (config/config.py), which depends on QgsApplication and QgsProject:
only the values it already computed (``ENV_VARS``, when the plugin runs in this process) are read.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _plugin_env_vars() -> dict:
    """``ENV_VARS`` of the FilterMate plugin running in this process, ``{}`` otherwise.

    Read from the plugin module QGIS already imported, never imported here:
    that would initialise QGIS-bound state (tests).
    """
    from .plugin_package import plugin_package_names
    for package in plugin_package_names():  # whatever the plugin folder name
        name = f"{package}.config.config"
        env_vars = getattr(sys.modules.get(name), "ENV_VARS", None)
        if isinstance(env_vars, dict) and env_vars:
            return env_vars
    return {}


def _qgis_profile_dir() -> str:
    """Folder of the running QGIS profile (``QgsApplication.qgisSettingsDirPath()``), "" outside QGIS."""
    settings = _plugin_env_vars().get("QGIS_SETTINGS_PATH")
    if settings:
        return str(settings)
    application = getattr(sys.modules.get("qgis.core"), "QgsApplication", None)
    try:
        path = application.qgisSettingsDirPath() if application is not None else ""
    except Exception:
        path = ""
    return path if isinstance(path, str) else ""


def _default_export_root() -> Path:
    """User-chosen export folder, otherwise a suggestion in Documents; never in the QGIS profile."""
    chosen = configured_export_root()
    if chosen is not None:
        return chosen
    return Path.home() / 'Documents' / 'FilterMate' / 'exports'


EXPORT_FOLDER_KEY = 'FilterMate/agent/export_folder'


def configured_export_root():
    """Only a valid folder explicitly chosen by the user; no implicit directory creation."""
    try:
        from qgis.core import QgsSettings
        from .export_root import assert_export_destination
        value = QgsSettings().value(EXPORT_FOLDER_KEY, '', type=str)
        if not isinstance(value, str) or not value.strip():
            return None
        root = Path(value).expanduser()
        if not root.is_absolute() or not root.is_dir():
            return None
        assert_export_destination(root)
        return root
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
