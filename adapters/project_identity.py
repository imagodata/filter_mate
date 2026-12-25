# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
from typing import Any, NamedTuple, Tuple
from urllib.parse import parse_qs

from ..infrastructure.logging.redaction import mask_uri_secrets


class ProjectFile(NamedTuple):
    """Where a project is saved; ``name`` is empty for one never saved."""

    name: str
    folder: str
    file_name: str = ""  # QgsProject.fileName(), as given
    on_disk: bool = False

    @property
    def identity(self) -> Tuple[str, str]:
        """``(project_name, project_path)`` of its row."""
        return self.name, self.folder

    @property
    def place(self) -> str:
        """In one text: the path of the file, the URI without the password, "" for one never saved."""
        return f"{self.folder.rstrip('/')}/{self.name}" if self.on_disk else self.folder


def project_file(project: Any) -> ProjectFile:
    """Where ``project`` (a QgsProject) is saved."""
    path = project.absoluteFilePath()
    if path:
        return ProjectFile(os.path.basename(path), project.absolutePath(), project.fileName(), True)
    uri = project.fileName()
    if not uri:
        return ProjectFile("", "")
    place, _mark, query = uri.partition("?")
    said = parse_qs(query)
    name = next((said[key][0] for key in ("projectName", "project") if said.get(key)), "")
    return ProjectFile(name or place.rsplit("/", 1)[-1] or place, mask_uri_secrets(uri), uri)
