# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
from typing import Any, NamedTuple, Optional, Tuple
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
    """The file the project of QGIS was read from and the one it was saved in since, until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there).
    """

    def __init__(self, project: Any) -> None:
        self._project = project
        self.first, self.saved = project_file(project), None  # type: ProjectFile, Optional[ProjectFile]
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _read(self, *_args: Any) -> None:
        self.first, self.saved = project_file(self._project), None

    def _written(self, *_args: Any) -> None:
        """Another file than the first; the same one again (what wrote the project aside named it back) is no copy."""
        now = project_file(self._project)
        if not self.first.name:
            self.first = now  # a first save: FilterMate knows nothing of it
        self.saved = now if now.name and now.identity != self.first.identity else None

    def stop(self) -> Optional[Tuple[ProjectFile, ProjectFile]]:
        """``(first, saved)`` when the project is the copy of another; None. It listens no more."""
        slots, self._slots = self._slots, ()
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        return (self.first, self.saved) if self.saved is not None else None
