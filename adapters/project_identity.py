# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
import time
import weakref
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple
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


class SavedCopy(NamedTuple):
    """A file the project was saved in under another name."""

    first: ProjectFile  # that of the project then; its name is empty for one never saved before
    saved: ProjectFile
    since: float  # when QGIS said it saved
    written: bool  # for sure: a .qgz is said saved before it is on the disk, and when it cannot be
    before: Tuple[int, ...]  # the file at that time (_on_disk_now)
    settled: bool = False  # a turn of the event loop later QGIS had no error to say, and the project still this name

    def is_in(self) -> bool:
        """Whether the file holds the copy."""
        return self.written or self.settled or (self.saved.on_disk and _on_disk_now(self.saved) != self.before)

    def is_kept(self) -> bool:
        """Whether it is a project of the user, on screen or not: a file written aside, and named back at once, is
        none, nor is one that is there no more."""
        return self.settled and (not self.saved.on_disk or bool(_on_disk_now(self.saved)))


def _next_turn(callback: Callable[[], None]) -> None:
    from qgis.PyQt.QtCore import QTimer
    QTimer.singleShot(0, callback)


class SavedBeforeOpening:
    """Which files the projects of QGIS were saved in under another name, until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there). 2026-12-26: so was one stored in a database once
    read again, and one that was not on screen any more when FilterMate was opened; and a project FilterMate had never
    seen, saved over one it knew, was given the settings of the project written over.

    Each file written is remembered with the one its project was read from: the project may be named back after it was
    written aside, or read again. A project read from a file QGIS said saved and could not write is the one that was
    there, with what FilterMate keeps of it.
    """

    def __init__(self, project: Any, later: Callable[[Callable[[], None]], None] = _next_turn) -> None:
        self._project, self._later = project, later
        self._first = project_file(project)  # that of the project on screen: the file it was read from, or a copy of
        self._copies: Dict[Tuple[str, str], SavedCopy] = {}
        self._said: Optional[ProjectFile] = None  # the last file said saved, until the next turn of the event loop
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.fileNameChanged, self._named), (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _read(self, *_args: Any) -> None:
        self._said = None  # what QGIS has to say is of this reading from now on
        now = project_file(self._project)
        copy = self._copies.get(now.identity)
        if copy is not None and copy.is_in():
            self._first = copy.first
        else:
            self._copies.pop(now.identity, None)
            self._first = now

    def _named(self, *_args: Any) -> None:
        """A new project made from a template is read under the name of the template, which QGIS takes off after."""
        if not project_file(self._project).name:
            self._read()

    def _written(self, *_args: Any) -> None:
        self._said = now = project_file(self._project)
        if now.identity == self._first.identity:
            self._copies.pop(now.identity, None)  # written over by the first file
            return
        copy = self._copies.get(now.identity)
        if copy is None or copy.first.identity != self._first.identity or not copy.is_in():
            zipped = now.file_name.lower().endswith(".qgz")
            self._copies[now.identity] = SavedCopy(self._first, now, time.time(), now.on_disk and not zipped,
                                                   _on_disk_now(now))
        weak_self = weakref.ref(self)
        self._later(lambda: (watch := weak_self()) and watch._settle(now))

    def _settle(self, saved: ProjectFile) -> None:
        """A turn of the event loop after QGIS said ``saved`` saved: it says why when it could not write it, the only
        sign there is of a project stored in a database."""
        if self._said != saved:  # another file since, another project
            return
        self._said = None
        copy = self._copies.get(saved.identity)
        if copy is not None and project_file(self._project) == saved and not self._project.error() \
                and (copy.is_in() or not saved.on_disk):
            self._copies[saved.identity] = copy._replace(settled=True)

    def stop(self) -> List[SavedCopy]:
        """The files saved under another name, the first one first: the one of the project on screen, ``settled`` or
        not, and those of the projects that were. It listens no more."""
        slots, self._slots = self._slots, ()
        self._said = None
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        now = project_file(self._project)
        copies, self._copies = self._copies, {}
        found = [copy._replace(saved=now) if name == now.identity else copy
                 for name, copy in copies.items() if name == now.identity or copy.is_kept()]
        return sorted(found, key=lambda copy: copy.since)
