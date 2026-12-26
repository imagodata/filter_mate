# -*- coding: utf-8 -*-
"""What names a project in FilterMate's database (``fm_projects.project_name``, ``project_path``).

A file has its name and its folder. A project stored in a database (``postgresql:``, ``geopackage:``) has no path for
QGIS (``absoluteFilePath()`` is empty): its name there, and its URI without the password. 2026-12-24: it was found by a
variable FilterMate wrote into it, which a « Save as » took along and which was lost without a second save.
"""
import os
import time
import weakref
from dataclasses import dataclass
from typing import Any, Callable, FrozenSet, List, NamedTuple, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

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


UNTOLD = ("?",)  # _stamp of a project whose storage does not say when it was written


def _stamp(saved: ProjectFile) -> Tuple[Any, ...]:
    """What tells one writing of a project from the next, in a file or in a database; () when there is none."""
    if saved.on_disk:
        try:
            found = os.stat(saved.file_name)
        except (OSError, ValueError):
            return ()
        return found.st_mtime_ns, found.st_size, found.st_ino
    try:  # as QgsProject.lastModified, which QGIS reads after each save too, but of any project
        from qgis.core import QgsApplication
        storage = QgsApplication.projectStorageRegistry().projectStorageFromUri(saved.file_name)
        found, said = storage.readProjectStorageMetadata(saved.file_name)
        return (said.lastModified.toMSecsSinceEpoch(),) if found else ()
    except Exception:  # an extension may add storages of its own
        return UNTOLD


def _in_database(uri: str) -> Tuple[Any, ...]:
    """What names a project in its database: two URIs may differ by the user, or how they connect."""
    parts = urlsplit(uri)
    said = parse_qs(parts.query)
    if not said.get("project") and not said.get("projectName"):  # a storage of an extension: all of it counts
        return (uri,)
    return (parts.scheme, parts.hostname, parts.port, parts.path, *(said.get(key) for key in (
        "service", "dbname", "schema", "project", "projectName")))


def _same_place(first: ProjectFile, saved: ProjectFile) -> bool:
    """One project by two names: a drive and its share, a link, the case of a letter, another user of the database."""
    if not first.name or first.on_disk != saved.on_disk:
        return False
    try:
        if not first.on_disk:
            return _in_database(first.file_name) == _in_database(saved.file_name)
        one, other = os.stat(first.file_name), os.stat(saved.file_name)
    except (OSError, ValueError):
        return False
    return bool(one.st_ino) and (one.st_ino, one.st_dev) == (other.st_ino, other.st_dev)


def _next_turn(callback: Callable[[], None]) -> None:
    from qgis.PyQt.QtCore import QTimer
    QTimer.singleShot(0, callback)


@dataclass(eq=False)
class SavedCopy:
    """A project saved under another name than the one it was read under; or, with no ``first``, the file someone else
    wrote since: another window of QGIS, a colleague, the user who put the former one back."""

    first: Optional[ProjectFile]  # the file it was read from; its name is empty for a new one
    saved: ProjectFile
    since: float = 0  # when QGIS said it saved, the first time
    itself: bool = False  # the project of ``first`` all the same; with no ``first``, one that is no copy any more
    layers: FrozenSet[str] = frozenset()  # the ids of its layers
    before: Tuple[Any, ...] = ()  # _stamp when QGIS said it saved the last time, before it wrote
    after: Optional[Tuple[Any, ...]] = None  # and once it had written; None: not known to have
    waits: bool = False  # whether it wrote the last time is not known yet
    kept: bool = False  # a project of the user, that is there, not one written aside by another extension


class SavedBeforeOpening:
    """Which files the projects of QGIS were saved in under another name, until FilterMate is opened.

    2026-12-25: a project saved under another name before FilterMate was opened in the session was a project never
    seen: the settings of its layers, its favorites, its history and the lines ticked in EXPORTING stayed with the
    first file (FilterMateApp follows what is saved once it is there). 2026-12-26: so was one stored in a database once
    read again, and one that was not on screen any more when FilterMate was opened; and a project FilterMate had never
    seen, saved over one it knew, was given the settings of the project written over.

    Every copy is noted, in the order they are made: DatabaseManager.follow_saved_before goes through them again. What
    is kept of a project written over goes there, so a copy is one QGIS did write (``_settle``), and a file that may
    still hold its own project is said so (``itself``, or no ``first``).
    """

    def __init__(self, project: Any, later: Callable[[Callable[[], None]], None] = _next_turn) -> None:
        self._project, self._later = project, later
        self._first = self._name = project_file(project)  # what the project on screen was read from, and its name now
        self._unread: Optional[ProjectFile] = None  # a file QGIS could not read, whose name the empty project has
        self._copies: List[SavedCopy] = []
        self._slots = ((project.cleared, self._read), (project.readProject, self._read),
                       (project.fileNameChanged, self._named), (project.projectSaved, self._written))
        for signal, slot in self._slots:
            signal.connect(slot)

    def _last(self, saved: ProjectFile) -> Optional[SavedCopy]:
        return next((copy for copy in reversed(self._copies) if copy.saved.identity == saved.identity), None)

    def _read(self, *_args: Any) -> None:
        self._settle(gone=True)  # saved, then closed at once: the question QGIS asks before it opens another project
        self._first = self._name = now = project_file(self._project)
        self._unread = None
        copy = self._last(now) if now.name else None
        if copy is None:
            return
        if copy.after != _stamp(now):
            layers = frozenset(self._project.mapLayers())
            self._changed(copy, bool(layers and copy.layers and not layers & copy.layers))
        self._last(now).kept = True

    def _changed(self, copy: SavedCopy, another: bool = False) -> None:
        self._copies.append(SavedCopy(None, copy.saved, itself=another, layers=copy.layers, after=_stamp(copy.saved),
                                      kept=copy.kept))

    def _named(self, *_args: Any) -> None:
        now = project_file(self._project)
        if not now.name:  # closed; or made from a template, read under its name, which QGIS takes off after
            self._read()
            return
        if self._project.error():  # kept until QGIS reads or writes again
            if self._name is self._first and not self._first.name and not self._project.isDirty():
                self._unread = now  # since 4.0 QGIS says the name of a file it could not read
            self._settle()  # of the last save, before another one takes its place
        self._name = now
        self._brought_back(now)

    def _brought_back(self, now: ProjectFile) -> None:
        """Its backup takes the place of the file: QGIS opens it when it cannot read the file, whose name it then has."""
        if self._first.identity == (now.name + "~", now.folder):
            self._first, copy = now, self._last(now)
            if copy is not None:
                self._changed(copy, another=True)

    def _is_itself(self, now: ProjectFile) -> bool:
        first = self._first
        if _same_place(first, now):
            return True
        # With town_fr.qm beside it, QGIS saves town_fr.qgs each time it reads town.qgs
        stem, kind = os.path.splitext(now.name)
        return first.on_disk and now.folder == first.folder and kind == ".qgs" and stem.startswith(
            first.name.split(".")[0] + "_") and os.path.exists(os.path.join(now.folder, stem + ".qm"))

    def _written(self, *_args: Any) -> None:
        now = project_file(self._project)
        if not self._name.name:  # a name not said: before 4.0, that of a file it could not read; or a script's
            self._unread = now
        if not self._first.name and self._unread is not None and now.identity == self._unread.identity:
            self._first = now  # made again under its name
        self._name = now
        self._brought_back(now)
        copy = self._last(now)
        if now.identity == self._first.identity:
            if copy is None:
                return
        elif copy is None or copy.first is not self._first:  # read again since, it is another copy
            copy = SavedCopy(self._first, now, time.time(), self._is_itself(now))
            self._copies.append(copy)
        copy.layers, copy.before, copy.waits = frozenset(self._project.mapLayers()), _stamp(now), True
        if now.on_disk and not now.file_name.lower().endswith(".qgz"):  # else it is said saved before it is, and when
            copy.after, copy.before = copy.before, UNTOLD  # it cannot be
        weak_self = weakref.ref(self)
        self._later(lambda: (watch := weak_self()) and watch._settle())

    def _settle(self, gone: bool = False) -> None:
        """Which files were written, once QGIS is done with them: it has no error to say, and the file is another one.
        ``gone``: the project on screen goes, what is not known yet will not be."""
        for copy in [copy for copy in self._copies if copy.waits]:
            now, on_screen = _stamp(copy.saved), copy.saved.identity == self._name.identity
            refused = on_screen and bool(self._project.error())  # of the last save
            if copy.before != UNTOLD or not copy.saved.on_disk:
                written = now != copy.before or now == UNTOLD
                if not written and not refused and on_screen and not gone:
                    copy.kept = True
                    continue  # not done yet: the event loop turned as it said so
                if written and not refused:
                    copy.after = now
            copy.waits = False
            if copy.after is None:
                self._copies.remove(copy)
            elif on_screen:
                copy.kept = True
                if copy.itself and copy.first is not None:
                    self._first = copy.saved

    def stop(self) -> List[SavedCopy]:
        """The projects saved under another name, in their order. It listens no more."""
        slots, self._slots = self._slots, ()
        for signal, slot in slots:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):  # the project goes with QGIS
                pass
        self._settle(gone=True)
        for copy in {copy.saved.identity: copy for copy in self._copies}.values():  # the last one of each file
            now = _stamp(copy.saved)
            copy.kept = copy.kept and bool(now)
            if now != copy.after or now == UNTOLD:
                self._changed(copy)
        copies, self._copies = self._copies, []
        return copies
