# -*- coding: utf-8 -*-
"""Install a Processing script or model the agent wrote, on the user's click, where Processing reads them.

The file goes to the first scripts (or models) folder Processing reads that exists and can be written, else to the
default folder of the profile only when Processing reads it (else Install is refused: the file would never load);
the provider reloads, and the install counts only when an algorithm from that file is
in the toolbox. If none is, the file is removed (a replaced file is put back) and the error says why, with the last
message QGIS gave. Loading is the first time the code of a script runs.

The paths of the scripts installed here are kept in the settings of QGIS, from before the script first loads, and
forgotten only once their file is surely gone: a script loaded from such a path (as the
registry of ScriptUtils says, or as the file its code was read from says) is one the agent wrote, even after the user
edits it, and the agent asks before each run of it (or of a model with such a step).
Models are not recorded: they chain installed algorithms and hold no code.

Every ``processing`` import is guarded: without the Processing plugin, ``processing_available()`` is False.
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
import types
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ...core.agent.code_checks import reserved_name
from . import processing_tools as tools
from .processing_models import _identifier, build_model

RECORD_KEY = 'FilterMate/agent/installed_scripts'
_SUFFIXES = {'processing_script': '.py', 'model': '.model3'}
_MAX_REASON = 400


@dataclass(frozen=True)
class Installed:
    """What Install made: the file, the algorithms loaded from it, and why ``run_algorithm`` would refuse it."""

    path: str
    algorithm_ids: Tuple[str, ...]
    runnable: str  # "" when the agent can run it


NO_FOLDER, PROVIDER_MISSING, DID_NOT_LOAD, NAME_TAKEN = 'no_folder', 'provider_missing', 'did_not_load', 'name_taken'
_SETTING_KEYS = {'processing_script': 'Processing/Configuration/SCRIPTS_FOLDERS',
                 'model': 'Processing/Configuration/MODELS_FOLDER'}
_PROFILE_FOLDERS = {'processing_script': 'scripts', 'model': 'models'}


class InstallError(ValueError):
    """A refusal or a failure of Install that the card says in the user's language.

    ``reason`` is ``NO_FOLDER``, ``PROVIDER_MISSING``, ``DID_NOT_LOAD`` or ``NAME_TAKEN``; ``details`` the values its
    sentence names. ``str()`` stays the English text the log and the model read.
    """

    def __init__(self, text: str, reason: str, **details: Any) -> None:
        super().__init__(text)
        self.reason = reason
        self.details = details


def _script_utils():
    from processing.script import ScriptUtils
    return ScriptUtils


def processing_available() -> bool:
    """Whether Processing is loaded, with its scripts and models providers; never raises."""
    try:
        _script_utils()
        registry = tools._registry()
        return registry.providerById('script') is not None and registry.providerById('model') is not None
    except Exception:  # an ImportError, or anything a half-loaded plugin raises: Install is not offered
        return False


def _folders(kind: str) -> Tuple[List[str], str]:
    """The folders Processing reads for ``kind``, in order, and the default folder of the profile (read only when
    it is in that list: the models provider reads only the folders of its setting once it is set)."""
    if kind == 'processing_script':
        scripts = _script_utils()
        default = scripts.defaultScriptsFolder()
        # The scripts provider always reads its default folder after those of the setting.
        return list(scripts.scriptsFolders() or []) + [default], default
    from qgis.core import QgsProcessingUtils
    if callable(getattr(QgsProcessingUtils, 'modelFolders', None)):  # QGIS 4: the models provider is in C++
        return list(QgsProcessingUtils.modelFolders() or []), QgsProcessingUtils.defaultModelFolder()
    from processing.modeler.ModelerUtils import ModelerUtils
    return list(ModelerUtils.modelsFolders() or []), ModelerUtils.defaultModelsFolder()


def target_path(kind: str, name: str) -> str:
    """The file Install would write for ``name``: ``<folder>/<name>.py`` or ``<folder>/<name>.model3``.

    The first folder Processing reads that exists and can be written; else the default folder of the profile when
    Processing reads it and it is not made yet (Install makes it). A file anywhere else would never load.

    Raises:
        ValueError: A kind that is not installed, a name that is not a plain identifier, or no folder Processing
            reads can be written.
        ImportError: Processing is not loaded.
    """
    if kind not in _SUFFIXES:
        raise ValueError(f'only a processing_script or a model is installed, not {kind!r}')
    _identifier(name, 'name')
    if reserved_name(name):
        raise ValueError(f'name: {name} is the name of a device on Windows, choose another')
    folders, default = _folders(kind)
    folders = [item for item in (str(item or '').strip() for item in folders) if item]
    folder = next((item for item in folders if os.path.isdir(item) and os.access(item, os.W_OK)), None)
    if folder is None and default and not os.path.exists(default) and any(_same(default, item) for item in folders):
        folder = default
    if folder is None:
        what = 'scripts' if kind == 'processing_script' else 'models'
        raise InstallError(f'no {what} folder Processing reads can be written: ' + ('; '.join(folders) or 'none is set')
                           + '. Choose one in the Processing options', NO_FOLDER, kind=kind, folders=tuple(folders))
    return os.path.join(os.path.abspath(folder), name + _SUFFIXES[kind])


def _same(first: Optional[str], second: Optional[str]) -> bool:
    if not first or not second:
        return False
    return _resolved(first) == _resolved(second)


def _resolved(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def read_by_processing(path: str) -> bool:
    """Whether Processing loads the file at ``path`` at its next start or refresh, without asking anything: a ``.py``
    in a folder it reads for scripts, a ``.model3`` in one it reads for models, subfolders included. Loading a script
    runs its code: Save as… refuses such a file, Install is the way that asks first.

    The folders of the Processing options are also read from the settings of QGIS, with the default folders of the
    profile: with the Processing plugin turned off, or before it read its options, the folders it will read once it
    starts are refused as well (2026-12-01).

    Raises:
        Exception: The folders could be read neither from Processing nor from the settings (the caller refuses).
    """
    suffix = os.path.splitext(str(path or ''))[1].lower()
    kind = next((kind for kind, known in _SUFFIXES.items() if known == suffix), None)
    if kind is None:
        return False
    target = _resolved(path)
    try:
        folders = list(_folders(kind)[0])
    except ImportError:  # the plugin turned off: its options are still in the settings of QGIS
        folders = []
    for folder in folders + _setting_folders(kind):
        folder = str(folder or '').strip()
        if not folder:
            continue
        folder = _resolved(folder)
        try:
            if os.path.commonpath([target, folder]) == folder:
                return True
        except ValueError:  # on another drive (Windows)
            continue
    return False


def _setting_folders(kind: str) -> List[str]:
    """The folders of the Processing options for ``kind`` as the settings of QGIS hold them (what the plugin reads
    when it starts), and the default folder of the profile."""
    from qgis.core import QgsApplication, QgsSettings
    value = QgsSettings().value(_SETTING_KEYS[kind], '')
    items = value if isinstance(value, (list, tuple)) else str(value or '').split(';')
    folders = [str(item).strip() for item in items if str(item or '').strip()]
    profile = getattr(QgsApplication, 'qgisSettingsDirPath', None)
    base = profile() if callable(profile) else ''
    if base:
        folders.append(os.path.join(base, 'processing', _PROFILE_FOLDERS[kind]))
    return folders


def _script_source(name: str) -> Optional[str]:
    """The file the scripts provider loaded the algorithm ``name`` from."""
    try:
        return _script_utils().findAlgorithmSource(name)
    except ImportError:
        return None


# --- the record of the scripts the agent wrote -------------------------------------------------------------------

def _gone(path: str) -> bool:
    """Whether the file is surely gone: its folder can be read and the file is not in it. A folder out of reach (a
    network share offline, a removable drive taken out) says nothing: the file may come back with it."""
    folder = os.path.dirname(path)
    return os.path.isdir(folder) and os.access(folder, os.R_OK | os.X_OK) and not os.path.isfile(path)


def _recorded() -> List[str]:
    """The paths of the scripts installed here, but those whose file is surely gone (``_gone``): they are forgotten."""
    from qgis.core import QgsSettings
    settings = QgsSettings()
    value = settings.value(RECORD_KEY, [])
    if isinstance(value, str):  # QSettings gives a list of one as its only text
        value = [value] if value else []
    paths = [str(item) for item in value or [] if item]
    kept = [path for path in paths if not _gone(path)]
    if kept != paths:
        settings.setValue(RECORD_KEY, kept)
    return kept


def _record(path: str) -> None:
    from qgis.core import QgsSettings
    paths = _recorded()
    if not any(_same(path, known) for known in paths):
        QgsSettings().setValue(RECORD_KEY, paths + [os.path.abspath(path)])


def is_agent_script(algorithm_id: str) -> bool:
    """Whether running ``algorithm_id`` runs a script the agent installed: the script itself, or a model with such
    a step. What cannot be read counts as such a step: a step whose algorithm is missing, a cycle, models nested
    deeper than ``processing_tools._MAX_MODEL_DEPTH``.

    With no script recorded, no script of the agent can run: False. Otherwise a check that cannot complete (Processing
    half loaded, a registry going away, the record unreadable) raises, ImportError included: the policy of the chat
    then asks, and the accessor refuses it to any other caller (fail closed)."""
    recorded = _recorded()
    if not recorded:
        return False
    algorithm = tools._registry().algorithmById(str(algorithm_id or ''))
    if algorithm is None:
        return False
    return _holds_agent_script(algorithm, recorded, ())


def _holds_agent_script(algorithm, recorded: List[str], ancestors: Tuple[str, ...]) -> bool:
    if tools._is_model(algorithm):
        if algorithm.id() in ancestors or len(ancestors) >= tools._MAX_MODEL_DEPTH:
            return True  # what cannot be read is asked
        for child in tools._children(algorithm).values():
            resolved = tools._child_algorithm(child)
            if resolved is None or _holds_agent_script(resolved, recorded, ancestors + (algorithm.id(),)):
                return True
        return False
    if not algorithm.id().startswith('script:'):
        return False
    # The registry of ScriptUtils names the last file that defined this name, the toolbox runs the first one: both
    # are read, and either recorded makes it a script of the agent.
    # Read here without _script_source, which turns a missing Processing into None: the check must not pass for it.
    files = _code_files(algorithm) | {_script_utils().findAlgorithmSource(algorithm.name())}
    return any(_same(source, path) for source in files for path in recorded)


def _code_files(algorithm) -> set:
    """The files the Python code of ``algorithm`` was read from: the methods of its classes, and a function it holds
    (``@alg`` keeps the decorated function on the instance)."""
    found = set()
    holders = [vars(klass) for klass in type(algorithm).__mro__] + [getattr(algorithm, '__dict__', {})]
    for holder in holders:
        for value in list(holder.values()):
            function = getattr(value, '__func__', value)  # a staticmethod or a classmethod
            if isinstance(function, types.FunctionType):
                found.add(function.__code__.co_filename)
    return found


# --- install -------------------------------------------------------------------------------------------------------

@contextmanager
def _heard(path: str):
    """What QGIS says while a provider reloads: messages of its log, and an exception a script let escape (SIP hands
    it to ``sys.excepthook``: in QGIS a dialog, in a bare Python with PyQt an abort)."""
    from qgis.core import QgsApplication
    heard: Dict[str, List[str]] = {'messages': [], 'errors': []}
    log = QgsApplication.messageLog()

    def message(text, *_):
        heard['messages'].append(str(text))

    hook = sys.excepthook

    def caught(kind, value, trace):
        lines = [frame.lineno for frame in traceback.extract_tb(trace) if _same(frame.filename, path)]
        if not lines:  # raised elsewhere (a slot of another plugin, another script): QGIS shows it as usual
            hook(kind, value, trace)
            return
        heard['errors'].append(f'{kind.__name__} at line {lines[-1]}: {value}')

    log.messageReceived.connect(message)
    sys.excepthook = caught
    try:
        yield heard
    finally:
        sys.excepthook = hook
        try:
            log.messageReceived.disconnect(message)
        except (TypeError, RuntimeError):
            pass


def _refresh(provider_id: str, path: str) -> Dict[str, List[str]]:
    provider = tools._registry().providerById(provider_id)
    if provider is None:
        raise InstallError(f'the Processing provider {provider_id!r} is not loaded', PROVIDER_MISSING)
    with _heard(path) as heard:
        provider.refreshAlgorithms()
    return heard


def _reason(heard: Dict[str, List[str]], path: str) -> str:
    """The message of QGIS that names the file, else the exception a script let escape, else the last message."""
    stem = os.path.splitext(os.path.basename(path))[0]
    named = [text for text in heard['messages'] if stem in text]
    found = (named or heard['errors'] or heard['messages'] or [''])[-1]
    text = ' '.join(found.split())
    return text if len(text) <= _MAX_REASON else text[:_MAX_REASON] + '…'


def _write(path: str, write, replace: bool) -> Optional[bytes]:
    """Write the file with ``write(path)``; the bytes of the file it replaced, or None.

    Raises:
        FileExistsError: The file exists and ``replace`` is False.
    """
    previous = None
    if os.path.exists(path):
        if not replace:
            raise FileExistsError(path)
        with open(path, 'rb') as stream:
            previous = stream.read()
    os.makedirs(os.path.dirname(path), exist_ok=True)  # the default folder of a new profile (QGIS 4 models)
    write(path)
    return previous


def _undo(path: str, previous: Optional[bytes]) -> None:
    if previous is None:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    else:
        with open(path, 'wb') as stream:
            stream.write(previous)


def _failed(provider_id: str, path: str, previous: Optional[bytes], why: str, algorithm: str = '',
            source: str = '') -> InstallError:
    """Take the file back, reload without it, and say why it did not load. A script file removed leaves the record
    (``_recorded`` forgets it); one put back stays recorded: asked at each run, the safe side.

    ``algorithm`` and ``source``: the name already in the toolbox and the file it comes from (``NAME_TAKEN``)."""
    _undo(path, previous)
    _recorded()
    _refresh(provider_id, path)
    name = os.path.basename(path)
    text = (f'did not load: {name}' + (f' ({why})' if why else '') + '; the file was removed'
            + (' and the previous one put back' if previous is not None else ''))
    if algorithm:
        return InstallError(text, NAME_TAKEN, file=name, algorithm=algorithm, source=source,
                            restored=previous is not None)
    return InstallError(text, DID_NOT_LOAD, file=name, why=why, restored=previous is not None)


def _runnable(algorithms) -> str:
    return next((reason for reason in (tools._why_not(algorithm) for algorithm in algorithms) if reason), '')


def install_script(name: str, code: str, replace: bool = False) -> Installed:
    """Write a Processing script, reload the scripts provider and check an algorithm from that file is listed.

    Raises:
        FileExistsError: A file of that name is there and ``replace`` is False.
        ValueError: A bad name, or the script did not load ("did not load: …"; the file was removed).
        ImportError: Processing is not loaded.
    """
    if not isinstance(code, str):
        raise ValueError('the code of a script is a text')
    path = target_path('processing_script', name)
    provider = tools._registry().providerById('script')
    if provider is None:
        raise InstallError("the Processing provider 'script' is not loaded", PROVIDER_MISSING)
    # Which file each algorithm of the toolbox came from, before: a name taken by another script is not ours.
    before = {algorithm.id(): _script_source(algorithm.name()) for algorithm in provider.algorithms()}

    def write(target):
        with open(target, 'w' if replace else 'x', encoding='utf-8') as stream:
            stream.write(code)
    previous = _write(path, write, replace)
    # Recorded before its code first runs (the reload): a crash while it loads, or a file that cannot be removed
    # after (locked on Windows), leaves a script that loads at the next start, and each run of it is asked.
    _record(path)
    heard = _refresh('script', path)
    loaded = [algorithm for algorithm in provider.algorithms() if _same(_script_source(algorithm.name()), path)]
    if not loaded:
        raise _failed('script', path, previous, _reason(heard, path))
    taken = next((before[algorithm.id()] for algorithm in loaded
                  if before.get(algorithm.id()) and not _same(before[algorithm.id()], path)), None)
    if taken:
        raise _failed('script', path, previous, f'an algorithm named {loaded[0].name()!r} is already in the toolbox, '
                      f'from {taken}', algorithm=loaded[0].name(), source=str(taken))
    return Installed(path, tuple(algorithm.id() for algorithm in loaded), _runnable(loaded))


def install_model(definition: Dict[str, Any], replace: bool = False) -> Installed:
    """Build the model, write it as ``<name>.model3``, reload the models provider and check ``model:<name>`` is
    loaded from that file.

    Raises:
        FileExistsError: A file of that name is there and ``replace`` is False.
        ValueError: The definition is refused by ``build_model``, or the model did not load ("did not load: …").
        OSError: The file could not be written.
        ImportError: Processing is not loaded.
    """
    model = build_model(definition)
    path = target_path('model', model.name())

    def write(target):
        if not model.toFile(target):
            raise OSError(f'the model could not be written to {target}')
    previous = _write(path, write, replace)
    heard = _refresh('model', path)
    algorithm = tools._registry().algorithmById('model:' + model.name())
    source = getattr(algorithm, 'sourceFilePath', None) if algorithm is not None else None
    if algorithm is None:
        raise _failed('model', path, previous, _reason(heard, path))
    if callable(source) and source() and not _same(source(), path):
        raise _failed('model', path, previous, f'a model named {model.name()!r} is already in the toolbox, from '
                      f'{source()}', algorithm=model.name(), source=str(source()))
    return Installed(path, (algorithm.id(),), _runnable([algorithm]))


def model_text(definition: Dict[str, Any]) -> str:
    """The ``.model3`` XML of the definition, as Install writes it (for Copy and Save as…).

    Written by ``QgsProcessingModelAlgorithm.toFile`` in a temporary folder, then read back: the same document made in
    memory from Python (``QgsXmlUtils.writeVariant(model.toVariant(), …)``) is not the same on QGIS 4, where PyQt6
    turns some values of the variant map into invalid ones (``qgis_version``, ``outputGroup``; checked 2026-12-01).

    Raises:
        ValueError: The definition is refused by ``build_model``.
        OSError: The temporary file could not be written or read (no room, a temporary folder that cannot be
            written).
    """
    model = build_model(definition)
    with tempfile.TemporaryDirectory(prefix='filtermate_model_') as folder:
        path = os.path.join(folder, 'model.model3')
        if not model.toFile(path):
            raise OSError('the model could not be written')
        with open(path, encoding='utf-8') as stream:
            return stream.read()
