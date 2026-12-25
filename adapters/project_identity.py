# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
from typing import Any, Dict, NamedTuple, Optional, Tuple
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


class SavedBeforeOpening:
    """Which file the project of QGIS is a copy of, by « Save as », until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there).

    Each file written is remembered with the one its project was read from: the project may be named back after it was
    written aside, or read again. A project never saved before is a copy of nothing.
    """

    def __init__(self, project: Any) -> None:
        self._project = project
        self._first = project_file(project)  # that of the project on screen: the file it was read from, or a copy of
        self._copies: Dict[Tuple[str, str], ProjectFile] = {}
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.fileNameChanged, self._named), (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _read(self, *_args: Any) -> None:
        now = project_file(self._project)
        self._first = self._copies.get(now.identity, now)

    def _named(self, *_args: Any) -> None:
        """A new project made from a template is read under the name of the template, which QGIS takes off after."""
        if not project_file(self._project).name:
            self._read()

    def _written(self, *_args: Any) -> None:
        now = project_file(self._project)
        if self._first.name and now.identity != self._first.identity:
            self._copies[now.identity] = self._first
        else:  # the first file itself, or one written over by a project never saved before
            self._copies.pop(now.identity, None)

    def stop(self) -> Optional[Tuple[ProjectFile, ProjectFile]]:
        """``(first, saved)`` when the project on screen is the copy of another; None. It listens no more."""
        slots, self._slots = self._slots, ()
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        now = project_file(self._project)
        first = self._copies.get(now.identity)
        return (first, now) if first is not None and now.name else None
