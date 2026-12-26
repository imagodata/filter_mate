# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
import time
import weakref
from typing import Any, Callable, Dict, FrozenSet, List, NamedTuple, Optional, Tuple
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
    layers: FrozenSet[str] = frozenset()  # the ids of the layers it holds
    before: Tuple[int, ...] = ()  # the file when QGIS said so the last time (_on_disk_now)
    after: Optional[Tuple[int, ...]] = None  # and once it was written; None: not known to be
    kept: bool = False  # a project of the user: it kept this name after it was written, not written aside
    sure: bool = False  # the file is still as QGIS wrote it (stop)

    def as_written(self) -> bool:
        """Nobody wrote the file since: another window of QGIS, a colleague, the user who put the former one back. Of
        a project stored in a database, nothing is known of it."""
        return self.after is not None and (not self.saved.on_disk or _on_disk_now(self.saved) == self.after)


def _next_turn(callback: Callable[[], None]) -> None:
    from qgis.PyQt.QtCore import QTimer
    QTimer.singleShot(0, callback)


def _same_file(first: ProjectFile, saved: ProjectFile) -> bool:
    """One file by two paths (a drive and its share, a link)."""
    try:
        one, other = os.stat(first.file_name), os.stat(saved.file_name)
    except (OSError, ValueError):
        return False
    return bool(one.st_ino) and (one.st_ino, one.st_dev) == (other.st_ino, other.st_dev)


class SavedBeforeOpening:
    """Which files the projects of QGIS were saved in under another name, until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there). 2026-12-26: so was one stored in a database once
    read again, and one that was not on screen any more when FilterMate was opened; and a project FilterMate had never
    seen, saved over one it knew, was given the settings of the project written over.

    Each file written is remembered with the one its project was read from: the project may be named back after it was
    written aside, or read again. What is kept of a project written over goes: only what QGIS did write is remembered
    (``_confirm``), and not what it writes by itself in place of the file it read (``_is_itself``).
    """

    def __init__(self, project: Any, later: Callable[[Callable[[], None]], None] = _next_turn) -> None:
        self._project, self._later = project, later
        self._first = project_file(project)  # that of the project on screen: the file it was read from, or a copy of
        self._copies: Dict[Tuple[str, str], SavedCopy] = {}
        self._said: Optional[ProjectFile] = None  # the last file said saved, while the project has its name
        self._waits = False  # whether it was written is not known yet
        self._reading = False  # a project was read in this turn of the event loop
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.fileNameChanged, self._named), (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _next(self, slot: Callable[..., None], *args: Any) -> None:
        weak_self = weakref.ref(self)
        self._later(lambda: (watch := weak_self()) and slot(watch, *args))

    def _read(self, *_args: Any) -> None:
        self._confirm(kept=True)  # saved, then closed at once: the question QGIS asks before it opens another one
        self._said = None
        now = project_file(self._project)
        copy = self._copies.get(now.identity)
        self._first = copy.first if copy is not None and copy.as_written() else now
        if now.name:
            self._reading = True
            self._next(SavedBeforeOpening._was_read)

    def _was_read(self) -> None:
        self._reading = False

    def _named(self, *_args: Any) -> None:
        now = project_file(self._project)
        if not now.name:  # closed; or made from a template, read under its name, which QGIS takes off after
            self._read()
            return
        if self._said is not None and self._said != now:  # written aside and named back, or about to be saved again
            self._confirm(kept=False)
            self._said = None
        if self._is_backup(now):  # opened by QGIS in place of a file it cannot read, whose name it then has
            self._first = now

    def _is_backup(self, now: ProjectFile) -> bool:
        return self._first.identity == (now.name + "~", now.folder)

    def _is_itself(self, now: ProjectFile) -> bool:
        """The file written is that of the project on screen, though it was read under another name."""
        first = self._first
        if now.identity == first.identity or self._is_backup(now) or (
                first.on_disk and now.on_disk and _same_file(first, now)):
            return True
        # Opened with a translation beside it (town_fr.qm), QGIS writes town_fr.qgs as it reads town.qgs, each time
        return self._reading and now.folder == first.folder and now.name.lower().endswith(".qgs") \
            and now.name.startswith(os.path.splitext(first.name)[0] + "_")

    def _written(self, *_args: Any) -> None:
        now = project_file(self._project)
        if self._is_itself(now):
            self._copies.pop(now.identity, None)  # written over by the first file
            self._first, self._said = now, None
            return
        copy = self._copies.get(now.identity)
        disk = _on_disk_now(now)
        at_once = now.on_disk and not now.file_name.lower().endswith(".qgz")  # a .qgz is said saved before it is, and
        if copy is None or copy.first.identity != self._first.identity or (  # when it cannot be
                not at_once and not copy.as_written()):
            copy = SavedCopy(self._first, now, time.time())
        self._copies[now.identity] = copy._replace(saved=now, layers=frozenset(self._project.mapLayers()), before=disk,
                                                   after=disk if at_once else copy.after)
        self._said, self._waits = now, not at_once
        self._next(SavedBeforeOpening._settle, now)

    def _settle(self, saved: ProjectFile) -> None:
        if self._said == saved and project_file(self._project) == saved:
            self._confirm(kept=True)

    def _confirm(self, kept: bool) -> None:
        """Whether the last file said saved was written, once QGIS is done with it: the file is another one, or, the
        only sign there is of a project stored in a database, it has no error to say. Forgotten when it was not."""
        saved = self._said
        copy = self._copies.get(saved.identity) if saved is not None else None
        if copy is None:
            return
        if not saved.on_disk:
            copy = None if self._project.error() else copy._replace(after=())
        elif self._waits:
            disk = _on_disk_now(saved)
            if disk and disk != copy.before:
                copy = copy._replace(after=disk)
            elif not self._project.error():
                return  # not done yet: something of its own ran the event loop as QGIS said it saved
            elif copy.after is None:
                copy = None  # else it holds what was written there before
            self._waits = False
        if copy is None:
            del self._copies[saved.identity]
        else:
            self._copies[saved.identity] = copy._replace(kept=copy.kept or kept)

    def stop(self) -> List[SavedCopy]:
        """The files saved under another name, the first one first: that of the project on screen, and those of the
        projects that were, if they are still there. It listens no more."""
        slots, self._slots = self._slots, ()
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        now = project_file(self._project).identity
        self._confirm(kept=True)
        self._said = None
        copies, self._copies = self._copies, {}
        found = [copy._replace(sure=copy.as_written()) for name, copy in copies.items() if copy.after is not None and (
            name == now or copy.kept) and (not copy.saved.on_disk or _on_disk_now(copy.saved))]
        return sorted(found, key=lambda copy: copy.since)
