# -*- coding: utf-8 -*-
"""The names of the classes of LiDAR points (LAS), in the words of the user.

Those of the ASPRS standard are the ones QGIS writes in its own legends; those IGN adds for LiDAR HD are FilterMate's.
"""
import functools
import logging
from typing import Any, Dict

from qgis.PyQt.QtCore import QCoreApplication

try:
    from ...filtermate_core.domain.point_cloud_support import ASPRS_CLASS_NAMES
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.point_cloud_support import ASPRS_CLASS_NAMES

logger = logging.getLogger("FilterMate.PointCloud")


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


@functools.lru_cache(maxsize=1)
def class_names() -> Dict[int, str]:
    """``{code: name}`` of the known classes, read once: the language of QGIS does not change while it runs."""
    names = dict(ASPRS_CLASS_NAMES)
    try:
        from qgis.core import QgsPointCloudDataProvider
        said = QgsPointCloudDataProvider.translatedLasClassificationCodes()
        if isinstance(said, dict):
            names.update({code: str(said[code]) for code in names if said.get(code)})
    except Exception as exc:  # a QGIS without point clouds
        logger.debug(f"[PC] QGIS gave no class name: {exc}")
    names.update({64: _tr("Permanent above-ground structure"), 65: _tr("Artifact"), 66: _tr("Virtual point"),
                  67: _tr("Miscellaneous built structure")})
    return names


def class_name(code: Any) -> str:
    """The name of a class, "Class 42" for one the standard does not name."""
    try:
        return class_names().get(int(code)) or _tr("Class {0}").format(int(code))
    except (TypeError, ValueError):  # a project edited by hand
        return str(code)
