# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
import time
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


def _on_disk_now(saved: ProjectFile) -> Tuple[int, ...]:
    """What tells one writing of the file from the next; () when there is no file."""
    try:
        found = os.stat(saved.file_name)
    except (OSError, ValueError):
        return ()
    return found.st_mtime_ns, found.st_size, found.st_ino


class _Copy(NamedTuple):
    """A file the project was saved in under another name."""

    first: ProjectFile  # that of the project then
    since: float  # when QGIS said it saved
    written: bool  # for sure: a .qgz is said saved before it is on the disk, and when it cannot be
    before: Tuple[int, ...]  # the file at that time (_on_disk_now)

    def is_in(self, saved: ProjectFile) -> bool:
        """Whether the file holds the copy. Of a project stored in a database, nothing says so."""
        return self.written or (saved.on_disk and _on_disk_now(saved) != self.before)


class SavedBeforeOpening:
    """Which file the project of QGIS is a copy of, by « Save as », until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there).

    Each file written is remembered with the one its project was read from: the project may be named back after it was
    written aside, or read again. A project never saved before is a copy of nothing. A project read from a file QGIS
    said saved and could not write is the one that was there, with what FilterMate keeps of it.
    """

    def __init__(self, project: Any) -> None:
        self._project = project
        self._first = project_file(project)  # that of the project on screen: the file it was read from, or a copy of
        self._copies: Dict[Tuple[str, str], _Copy] = {}
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.fileNameChanged, self._named), (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _read(self, *_args: Any) -> None:
        now = project_file(self._project)
        copy = self._copies.get(now.identity)
        if copy is not None and copy.is_in(now):
            self._first = copy.first
        else:
            self._copies.pop(now.identity, None)
            self._first = now

    def _named(self, *_args: Any) -> None:
        """A new project made from a template is read under the name of the template, which QGIS takes off after."""
        if not project_file(self._project).name:
            self._read()

    def _written(self, *_args: Any) -> None:
        now = project_file(self._project)
        if not self._first.name or now.identity == self._first.identity:
            self._copies.pop(now.identity, None)  # written over by a project never saved before, or the first file
            return
        copy = self._copies.get(now.identity)
        if copy is None or copy.first.identity != self._first.identity or not copy.is_in(now):
            zipped = now.file_name.lower().endswith(".qgz")
            self._copies[now.identity] = _Copy(self._first, time.time(), now.on_disk and not zipped, _on_disk_now(now))

    def stop(self) -> Optional[Tuple[ProjectFile, ProjectFile, float]]:
        """``(first, saved, since)`` when the project on screen is the copy of another, saved the first time at
        ``since``; None. It listens no more."""
        slots, self._slots = self._slots, ()
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        now = project_file(self._project)
        copy = self._copies.get(now.identity)
        return (copy.first, now, copy.since) if copy is not None and now.name else None
