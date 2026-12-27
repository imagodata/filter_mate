# -*- coding: utf-8 -*-
"""Skills from elsewhere: the folder ``FilterMate/skills`` of the QGIS profile (trust ``user``) and the folder
``filtermate_skills`` next to the open project (trust ``project``).

They follow the standard of ``skills/README.md`` (a skill that does not is left out and logged). They are data, not
instructions of FilterMate: the user reads one and allows it before it is loaded the first time (``approved`` /
``approve``, by the fingerprint of its text and of where it comes from), it guides the chat only, and it gives no
tool (``core/agent/skills.set_extra``).

The library of the agent writes those of the profile (``save``, ``remove``, 27/12/2026) and turns one off (``turn``): a
skill turned off stays on the disk, and is neither listed nor loaded.
"""
from __future__ import annotations

import configparser
import json
import logging
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from ...core.agent import skill_files, skills

logger = logging.getLogger("FilterMate")
USER_FOLDER = "skills"
PROJECT_FOLDER = "filtermate_skills"
APPROVED_KEY = "FilterMate/agent/approved_skills"
OFF_KEY = "FilterMate/agent/skills_off"
MAX_APPROVED = 200
# The skills turned off, as last read: the library shows them, to turn them on again
OFF: Dict[str, skills.Skill] = {}


def user_folder() -> Optional[Path]:
    """``FilterMate/skills`` of the QGIS profile (next to the configuration of FilterMate)."""
    try:
        from ...config.config import ENV_VARS
        base = ENV_VARS.get("PLUGIN_CONFIG_DIRECTORY")
    except ImportError:
        base = None
    if not base:
        try:
            from qgis.core import QgsApplication
            base = os.path.join(QgsApplication.qgisSettingsDirPath(), "FilterMate")
        except Exception:
            return None
    return Path(base) / USER_FOLDER


def project_folder() -> Optional[Path]:
    """``filtermate_skills`` next to the open project file; None for a project never saved or kept in a database.

    The folder of the file itself, not a home path the project sets: it can be any place (the share of another
    computer too), which was then read at each request, on the main thread (2026-11-13). A project kept in a
    GeoPackage has no file path of its own: without a home path set, its home path is the folder of the GeoPackage.
    """
    try:
        from qgis.core import QgsProject
        project = QgsProject.instance()
        path = project.absoluteFilePath()
        if path:
            return Path(path).parent / PROJECT_FOLDER
        home = "" if project.presetHomePath() else project.homePath()
    except Exception:
        return None
    return Path(home) / PROJECT_FOLDER if home else None


@lru_cache(maxsize=1)
def running_version() -> str:
    """The version of ``metadata.txt`` of the plugin; "" when it cannot be read."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(str(Path(__file__).resolve().parents[2] / "metadata.txt"), encoding="utf-8")
        return parser.get("general", "version", fallback="").strip()
    except (configparser.Error, OSError, UnicodeDecodeError):
        return ""


def refresh() -> List[str]:
    """Read both folders again (the project may have changed); the reasons of the skills left out (``skills.LeftOut``)."""
    errors: List[str] = []
    found = {}
    off = set(_kept_list(OFF_KEY))
    OFF.clear()
    for folder, trust in ((user_folder(), "user"), (project_folder(), "project")):
        if folder is None:
            continue
        try:
            # A link is told before it is followed: one to a share would be reached at each request (2026-11-13).
            if folder.is_symlink() or skills._is_junction(str(folder)):
                errors.append(skills.LeftOut(folder.name, "a link, the skills are in a folder of their own", skills.LINK,
                                             trust))
                continue
            for name, skill in skills.read_folder(folder, trust=trust, errors=errors, limit=skills.MAX_EXTRA,
                                                  reserved=skills.RESERVED, running=running_version()).items():
                if _place(skill) in off:
                    OFF.setdefault(name, skill)  # that of the profile before that of the project
                    continue
                if name in found:  # the profile first: a project cannot replace a skill the user keeps
                    errors.append(skills.LeftOut(name, "a skill of the profile has that name", skills.IN_PROFILE, trust))
                    continue
                found[name] = skill
        except Exception as exc:  # whatever happens, the skills of a folder read before are not kept by mistake
            errors.append(skills.LeftOut(folder.name, f"not read ({type(exc).__name__})", skills.UNREADABLE, trust,
                                         error=type(exc).__name__))
    errors += skills.set_extra(found)
    for error in errors:
        logger.info("Agent skill left out: %s", error)
    return errors


def _kept_list(key: str) -> List[str]:
    try:
        from qgis.core import QgsSettings
        value = json.loads(str(QgsSettings().value(key, "[]") or "[]"))
    except Exception:
        return []
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _approved() -> List[str]:
    return _kept_list(APPROVED_KEY)


def _place(skill: "skills.Skill") -> str:
    return f"{skill.trust}\n{'' if skill.folder is None else skill.folder}"


def turn(skill: "skills.Skill", on: bool) -> None:
    """Turn a skill from elsewhere on or off, from the next request on (``refresh``)."""
    from qgis.core import QgsSettings
    kept = [item for item in _kept_list(OFF_KEY) if item != _place(skill)]
    if not on:
        kept = [*kept[-(MAX_APPROVED - 1):], _place(skill)]
    QgsSettings().setValue(OFF_KEY, json.dumps(kept))


def own_folder() -> Path:
    """The folder of the skills of the profile, made when missing; never through a link, which ``refresh`` refuses."""
    folder = user_folder()
    if folder is None:
        raise OSError("no QGIS profile")
    if folder.is_symlink() or skills._is_junction(str(folder)):
        raise skills.SkillError("the folder of the skills is a link", skills.LINK)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(draft: "skill_files.Draft", base: Optional["skills.Skill"] = None, trusted: bool = False) -> "skills.Skill":
    """Write a skill of the profile, new or in the place of ``base``, and read the folders again.

    ``trusted``: its words are those the user typed, or a text they had allowed: not asked again. A text that comes
    from a file is asked for at its first use, as one put in the folder by hand.

    Raises:
        skills.SkillError: The agent would leave it out, or the profile holds as many as are read.
        OSError: It cannot be written.
    """
    root = own_folder()
    there = [entry.name for entry in os.scandir(root)]
    if base is None:
        if sum(1 for name in there if (root / name / "SKILL.md").is_file()) >= skills.MAX_EXTRA:
            raise skills.SkillError("too many skills", skills.TOO_MANY, limit=skills.MAX_EXTRA)
        name = skill_files.name_for(draft.title, there)
    else:
        name = base.name
    folder = root / name
    text = skill_files.written(draft, name, base)
    skill = skill_files.checked(text, folder)
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or skills._is_junction(str(folder)):
        raise skills.SkillError("the folder of the skill is a link", skills.LINK)
    handle, waiting = tempfile.mkstemp(prefix="_", suffix=".md", dir=str(folder))
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(waiting, folder / "SKILL.md")  # whole or not at all: the agent may be reading it
    except BaseException:
        if os.path.exists(waiting):
            os.remove(waiting)
        raise
    refresh()
    made = skills.EXTRA.get(name) or OFF.get(name) or skill
    if trusted:
        remember(made)
    return made


def remove(skill: "skills.Skill") -> bool:
    """Put the folder of a skill of the profile in the trash; False when this system has none for it (a network
    drive): nothing is deleted then."""
    root, folder = user_folder(), skill.folder
    if skill.trust != "user" or root is None or folder is None or Path(folder).parent != root:
        return False
    from qgis.PyQt.QtCore import QFile
    trash = getattr(QFile, "moveToTrash", None)  # since Qt 5.15
    gone = trash(str(folder)) if trash is not None else False
    if isinstance(gone, tuple):  # (whether it went, where to)
        gone = gone[0]
    if gone:
        turn(skill, True)  # a skill written later under this name is on
        refresh()
    return bool(gone)


def approved(skill: "skills.Skill") -> bool:
    return skill.trust == "builtin" or skills.fingerprint(skill) in _approved()


# Skills the user said no to, until QGIS restarts or the text changes: a model must not ask again at each request
# until the user, tired of it, says yes (2026-11-13).
_declined: set = set()


def declined(skill: "skills.Skill") -> bool:
    return skills.fingerprint(skill) in _declined


def decline(skill: "skills.Skill") -> None:
    _declined.add(skills.fingerprint(skill))


def remember(skill: "skills.Skill") -> None:
    """The user allowed this text from this place: not asked again until it changes."""
    try:
        from qgis.core import QgsSettings
        kept = [item for item in _approved() if item != skills.fingerprint(skill)][-(MAX_APPROVED - 1):]
        QgsSettings().setValue(APPROVED_KEY, json.dumps(kept + [skills.fingerprint(skill)]))
    except Exception:
        logger.debug("Agent skill approval not kept", exc_info=True)
