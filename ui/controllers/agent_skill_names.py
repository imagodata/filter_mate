# -*- coding: utf-8 -*-
"""What the screen says of the skills of the agent: their titles and families in the language of the user, and why one
of their own was left out (list after « / », Library, thread).

A skill has three texts (skills/README.md): its name, typed after « / », never translated; its ``description``, the line
the model picks it by, in English; its ``title``, for people. The titles of ``SKILL.md`` are written again here, as the
translators read them (a test holds the two together). The words of a skill from elsewhere are never read here: the user
may not have read them yet.
"""
from __future__ import annotations

from typing import Dict, Tuple

from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent import skills
from ...core.agent.served import CLASS_DETECTION

CONNECTORS, OWN = "connectors", "own"
# The families of the list, in its order, and their skills in theirs: what one starts with first.
FAMILIES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("data", ("open-data", "openstreetmap", "geocoding", "datasets", "data-quality", "editing", "forms", "deliver")),
    ("map", ("cartography", "styles", "designer", "basemaps", "terrain", "charts", "cartograms", "projections", "layouts")),
    ("panels", ("panels", "modules", "panel-studio", "panel-review", "panel-widgets", "panel-design")),
    ("analysis", ("analysis", "workflows", "indicators", "spatial-statistics", "network-analysis", "raster-objects",
                  "imagery-analysis", "bathymetry")),
    ("networks", ("electric-networks", "telecom-fiber", "water-networks", "asset-maintenance")),
    ("territory", ("urban-planning", "land-parcels", "local-government", "mobility", "farming-forestry", "environment",
                   "natural-risks", "renewable-energy")),
    ("qgis", ("brainstorm", "find-skills", "configuration", "qgis-interface", "processing-diagnostics",
              "processing-models", "pyqgis")),
)
_FAMILY = {name: key for key, names in FAMILIES for name in names}
_RANK = {name: rank for rank, name in enumerate(name for _key, names in FAMILIES for name in names)}


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentSkills", text)


def titles() -> Dict[str, str]:
    return {
        "analysis": _tr("Analyse with Processing, fields and joins"),
        "asset-maintenance": _tr("Infrastructure assets and maintenance"),
        "basemaps": _tr("Find a basemap for this place"),
        "bathymetry": _tr("Find and compare bathymetry"),
        "brainstorm": _tr("Explore and refine a solution together"),
        "cartograms": _tr("Cartograms and maps out of the ordinary"),
        "cartography": _tr("Color, label and order the layers"),
        "charts": _tr("Draw charts and infographics"),
        "configuration": _tr("Configure FilterMate"),
        "data-quality": _tr("Check and repair the quality of data"),
        "datasets": _tr("Find datasets and suitable sources"),
        "deliver": _tr("Deliver data as files"),
        "designer": _tr("Coordinate styles, themes and print layouts"),
        "editing": _tr("Edit the data of a layer"),
        "electric-networks": _tr("Electricity distribution networks"),
        "environment": _tr("Environment and protected areas"),
        "find-skills": _tr("Find GIS, dataviz and related skills"),
        "farming-forestry": _tr("Farming and forestry"),
        "forms": _tr("Forms and relations for data entry"),
        "geocoding": _tr("Geocode addresses"),
        "imagery-analysis": _tr("Prepare satellite imagery and NDVI"),
        "indicators": _tr("Build indicators per area"),
        "land-parcels": _tr("Land and cadastral parcels"),
        "layouts": _tr("Print layouts and atlases"),
        "local-government": _tr("Local authority services"),
        "mobility": _tr("Mobility and transport"),
        "modules": _tr("Create custom panels and their widgets"),
        "natural-risks": _tr("Natural hazards and exposure"),
        "network-analysis": _tr("Prepare travel-time service areas"),
        "open-data": _tr("Bring data in: files, services, imagery"),
        "openstreetmap": _tr("Bring in what OpenStreetMap maps"),
        "panel-design": _tr("Arrange or split your custom panels"),
        "panel-review": _tr("Review a custom panel"),
        "panel-studio": _tr("Design panels and dashboards together"),
        "panel-widgets": _tr("Widgets for images, point clouds and statistics"),
        "panels": _tr("Set up EXPLORING, FILTERING and EXPORTING"),
        "processing-diagnostics": _tr("Diagnose QGIS Processing and discover extensions"),
        "processing-models": _tr("Processing models and designer"),
        "projections": _tr("Choose the projection of the map"),
        "pyqgis": _tr("Write PyQGIS for the expert mode"),
        "qgis-interface": _tr("Use the QGIS window"),
        "raster-objects": _tr("Objects on a raster, SAM and FLAIR") if CLASS_DETECTION else _tr("Objects on a raster, SAM"),
        "renewable-energy": _tr("Solar and wind site studies"),
        "spatial-statistics": _tr("Hot spots, clusters and scores"),
        "styles": _tr("Compose a finished style: palette, look, icons"),
        "telecom-fiber": _tr("Telecom and fibre networks"),
        "terrain": _tr("Draw the relief"),
        "urban-planning": _tr("Urban planning and zoning"),
        "water-networks": _tr("Drinking water networks"),
        "workflows": _tr("Chain the steps of a request"),
    }


def title(name: str) -> str:
    """The title of a skill of FilterMate in the language of the user; "" for a skill from elsewhere, a connector or a
    name no skill bears."""
    skill = skills.SKILLS.get(name)
    return "" if skill is None else titles().get(name, skill.title)


def family(name: str) -> str:
    """The heading a skill or a connector is listed under."""
    key = _FAMILY.get(name) or (CONNECTORS if name.startswith(skills.CONNECTOR_PREFIX) else OWN)
    return {
        "data": _tr("Data"),
        "map": _tr("Map and styles"),
        "panels": _tr("Panels"),
        "analysis": _tr("Analysis"),
        "networks": _tr("Networks"),
        "territory": _tr("Territory"),
        "qgis": _tr("FilterMate and QGIS"),
        OWN: _tr("Your skills"),
        CONNECTORS: _tr("Connectors"),
    }[key]


def rank(name: str) -> Tuple[int, str]:
    """The place of a skill in the list: by family, then the skills of the user, then the connectors, each by name."""
    last = len(_RANK) + (1 if name.startswith(skills.CONNECTOR_PREFIX) else 0)
    return _RANK.get(name, last), name


def left_out(line: skills.LeftOut) -> str:
    """Why a skill of the user was left out, in their language; the words of the standard for a fault of its header."""
    values = line.values
    said = {
        skills.TOO_LONG: _tr("Its instructions hold {size} characters: {limit} at most. Cut it in two."),
        skills.TOO_BIG: _tr("Its file {file} is over {limit} KB."),
        skills.LATER: _tr("It is written for FilterMate {version} or later."),
        skills.OTHER_NAME: _tr("Its SKILL.md is named “{given}”: the folder and the name must be the same."),
        skills.TAKEN: _tr("A skill of FilterMate has that name: rename its folder and its name."),
        skills.IN_PROFILE: _tr("A skill of your QGIS profile has that name: the one of the project is left out."),
        skills.KEPT_NAME: _tr("Names that start with “connector-” are kept for the connectors."),
        skills.LINK: _tr("It is a link: a skill is a folder of its own, with its own SKILL.md."),
        skills.HIDDEN: _tr("It holds a character that does not show on screen ({where})."),
        skills.TOO_MANY: _tr("There are too many of them: {limit} at most are read."),
        skills.UNREADABLE: _tr("It cannot be read ({error})."),
        skills.FULL: _tr("This folder holds more than {limit} entries: none is read."),
        skills.EMPTY: _tr("It has no instructions."),
        skills.UNREAD: _tr("It could not be read back once written."),
    }.get(line.code)
    if line.code == skills.RESOURCES:
        return _tr("Its file {file} does not follow the standard: {why}").format(file="requirements.json", why=line.reason)
    if said is None:
        return _tr("Its header does not follow the standard: {}").format(line.reason)
    return said.format(**values)
