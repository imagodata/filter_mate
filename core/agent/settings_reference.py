# -*- coding: utf-8 -*-
"""The settings of FilterMate as the agent reads them: one row per setting of ``config.default.json``.

Plain Python, no QGIS. ``config.default.json`` is the schema: each setting is a ``{"value": ...}`` leaf with a
description, and often choices or bounds. The value comes from the configuration the plugin runs with; a setting
missing there takes its default.

Only the ``APP`` part holds settings of the user: ``CURRENT_PROJECT`` is the state of the open project and the
hidden leaves (``_hidden``) are internal. A few values stay on this machine (``PRIVATE``): a name, local paths.
"""
from __future__ import annotations

import copy
import difflib
import json
import math
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "config.default.json"
ROOT = "APP"
# Their value names the user or their disk (a username in a path): the agent learns whether one is set, not what.
PRIVATE = frozenset({"APP.USER_IDENTITY", "APP.OPTIONS.CROSS_FILTER.cache_dir", "APP.OPTIONS.CROSS_FILTER.pdal_path"})
PRIVATE_SET, PRIVATE_EMPTY = "(set, kept on this machine)", "(empty)"
MAX_LISTED = 60
DEFAULT_LISTED = 25
_META_KEYS = frozenset({"value", "description", "choices", "min", "max", "_hidden", "_display_name", "applies_to",
                        "names"})


@dataclass(frozen=True)
class Setting:
    """One setting: where it is, what it holds and what it may hold."""

    path: str
    value: Any
    default: Any
    description: str
    where: str
    section_note: str = ""
    choices: Optional[Tuple[Any, ...]] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    applies_to: str = ""
    names: Optional[Tuple[str, ...]] = None  # a text of names, each one of these (``"zoom, identify"``)

    @property
    def section(self) -> str:
        return self.path.rsplit(".", 1)[0]

    @property
    def private(self) -> bool:
        return self.path in PRIVATE

    @property
    def changed(self) -> bool:
        return self.value != self.default

    def row(self, detailed: bool = False) -> Dict[str, Any]:
        """What a tool answers about it; private values are said set or empty only."""
        row: Dict[str, Any] = {"path": self.path, "value": self._shown(self.value), "description": self.description}
        if self.changed:
            row["default"] = self._shown(self.default)
        if self.choices is not None:
            row["choices"] = list(self.choices)
        if self.names is not None:
            row["names"] = list(self.names)
        if self.minimum is not None:
            row["min"] = self.minimum
        if self.maximum is not None:
            row["max"] = self.maximum
        if detailed:
            row["where"] = self.where
            if self.section_note:
                row["section"] = self.section_note
            if self.applies_to:
                row["applies_to"] = self.applies_to
            row["changed"] = self.changed
        return row

    def _shown(self, value: Any) -> Any:
        if not self.private:
            return value
        return PRIVATE_SET if value not in (None, "") else PRIVATE_EMPTY


def load_default(path: Optional[Path] = None) -> Dict[str, Any]:
    with open(path or DEFAULT_CONFIG_PATH, encoding="utf-8") as stream:
        return json.load(stream)


def _current(config: Any, keys: Sequence[str]) -> Tuple[bool, Any]:
    """(found, value) of a leaf in the configuration in use, wrapped (``{"value": ...}``) or raw."""
    node = config
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return False, None
        node = node[key]
    if isinstance(node, dict):
        return ("value" in node), node.get("value")
    return True, node


def _number(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def read_settings(current: Optional[Dict[str, Any]], default: Optional[Dict[str, Any]] = None) -> List[Setting]:
    """Every setting of the user, in the order of ``config.default.json``."""
    schema = default if default is not None else load_default()
    rows: List[Setting] = []

    def walk(node: Dict[str, Any], keys: List[str], titles: List[str], note: str) -> None:
        for key, child in node.items():
            if key.startswith("_") or not isinstance(child, dict) or child.get("_hidden"):
                continue
            path = keys + [key]
            if "value" in child:
                found, value = _current(current or {}, path)
                choices, names = child.get("choices"), child.get("names")
                rows.append(Setting(
                    path=".".join(path), value=value if found else child["value"], default=child["value"],
                    description=str(child.get("description", "")), where=" > ".join(titles + [key]),
                    section_note=note, choices=tuple(choices) if isinstance(choices, list) else None,
                    minimum=_number(child.get("min")), maximum=_number(child.get("max")),
                    applies_to=str(child.get("applies_to", "")),
                    names=tuple(str(n) for n in names) if isinstance(names, list) else None))
            elif not set(child) <= _META_KEYS:
                title = str(child.get("_display_name") or key)
                walk(child, path, titles + [title], str(child.get("description", "")) or note)

    root = schema.get(ROOT, {})
    walk(root, [ROOT], [str(root.get("_display_name") or ROOT)], "")
    return rows


def _folded(text: str) -> str:
    """Lower case, without accents, separators as spaces: 'Thème' finds 'theme', 'query cache' finds QUERY_CACHE."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()
    return "".join(char if char.isalnum() else " " for char in text)


def _haystack(setting: Setting) -> str:
    return _folded(" ".join((setting.path, setting.where, setting.description, setting.section_note)))


def find(settings: Sequence[Setting], query: str = "", section: str = "") -> List[Setting]:
    """The settings whose path, place or description hold every word of ``query``, under ``section`` when given;
    when no setting holds them all, those holding the most of them."""
    scope = list(settings)
    if section.strip():
        prefix = _section_key(settings, section)
        scope = [item for item in scope if item.path.upper() == prefix or item.path.upper().startswith(prefix + ".")]
    words = _folded(query).split()
    if not words:
        return scope
    scored = []
    for item in scope:
        haystack = _haystack(item)
        hits = sum(1 for word in words if word in haystack)
        if hits:
            scored.append((hits, item))
    if not scored:
        return []
    best = max(hits for hits, _item in scored)
    if best == len(words):
        return [item for hits, item in scored if hits == best]
    return [item for _hits, item in sorted(scored, key=lambda pair: -pair[0])]


def _section_key(settings: Sequence[Setting], section: str) -> str:
    """A section given as a path (APP.OPTIONS.QUERY_CACHE), its last part (QUERY_CACHE) or a title (Interface)."""
    wanted = section.strip().upper()
    sections = {item.section.upper() for item in settings}
    if wanted in sections or any(item.path.upper() == wanted for item in settings):
        return wanted
    for name in sorted(sections, key=len):
        if name.rsplit(".", 1)[-1] == wanted.replace(" ", "_"):
            return name
    for item in settings:
        titles = [part.strip().upper() for part in item.where.split(">")]
        if wanted in titles:
            parts = item.path.upper().split(".")
            return ".".join(parts[:titles.index(wanted) + 1])
    return wanted


def sections(settings: Sequence[Setting]) -> List[Dict[str, Any]]:
    """The sections, in order, with what they hold."""
    listed: Dict[str, Dict[str, Any]] = {}
    for item in settings:
        entry = listed.setdefault(item.section, {"section": item.section, "where": item.where.rsplit(" > ", 1)[0],
                                                 "description": item.section_note, "settings": 0, "changed": 0})
        entry["settings"] += 1
        entry["changed"] += int(item.changed)
    return list(listed.values())


def describe(settings: Sequence[Setting], query: str = "", section: str = "",
             changed_only: bool = False, limit: int = DEFAULT_LISTED) -> Dict[str, Any]:
    """The answer of ``describe_settings``: the sections when nothing is asked, else the settings found."""
    limit = max(1, min(int(limit or DEFAULT_LISTED), MAX_LISTED))
    if not query.strip() and not section.strip() and not changed_only:
        return {"sections": sections(settings), "settings_total": len(settings),
                "hint": "Give a query (words of the setting) or a section to list settings."}
    found = find(settings, query, section)
    if changed_only:
        found = [item for item in found if item.changed]
    answer: Dict[str, Any] = {"settings": [item.row() for item in found[:limit]], "matched": len(found)}
    if len(found) > limit:
        answer["more"] = f"{len(found) - limit} more: narrow the query or give a section."
    if not found:
        answer["hint"] = "Nothing matches: try other words (English names of the settings) or describe_settings alone."
    return answer


def get(settings: Sequence[Setting], path: str) -> Dict[str, Any]:
    """The answer of ``get_setting``; ``LookupError`` with the closest paths when there is none."""
    wanted = path.strip().upper()
    for item in settings:
        if item.path.upper() == wanted:
            return item.row(detailed=True)
    endings = [item for item in settings if item.path.upper().endswith("." + wanted)]
    if len(endings) == 1:
        return endings[0].row(detailed=True)
    paths = [item.path for item in settings]
    close = [item.path for item in endings] or difflib.get_close_matches(path.strip(), paths, n=5, cutoff=0.5)
    hint = f" Did you mean: {', '.join(close)}?" if close else " describe_settings finds a setting by words."
    raise LookupError(f"No setting {path.strip()!r}.{hint}")


# --- Changes the agent may propose (change_settings) ----------------------------------------------------------------

# The settings of the AGENT itself: an agent never widens what it may reach (platforms allowed, the section shown).
# The user changes them in the configuration tree; the agent tells them where.
AGENT_SECTION = "APP.OPTIONS.AGENT"
# A setting that makes FilterMate delete what it finds in a database when it closes: only the hand of the user turns it
# on, never a change the agent proposes, even asked first.
BY_HAND = frozenset({"APP.OPTIONS.POSTGRESQL_DROP_SESSION_VIEWS_ON_CLOSE"})
# How the panel looks: what the autonomous level changes without asking. Every other change is asked first.
DISPLAY_SECTION = "APP.DOCKWIDGET"
# Applied at once by the panel (ConfigModelManager.apply_settings); the others are read at their next use.
LIVE = frozenset({
    "APP.DOCKWIDGET.COLORS.ACTIVE_THEME", "APP.DOCKWIDGET.UI_PROFILE", "APP.DOCKWIDGET.LAYOUT_PRESET",
    "APP.DOCKWIDGET.ACTION_BAR_POSITION",
    "APP.DOCKWIDGET.SECTION_HEADERS", "APP.DOCKWIDGET.SECTION_HEIGHT", "APP.DOCKWIDGET.PANEL_SIZING",
    "APP.DOCKWIDGET.ACTION_BAR_VERTICAL_ALIGNMENT", "APP.OPTIONS.POINT_CLOUD.enabled", "APP.OPTIONS.RASTER.enabled",
    "APP.OPTIONS.CROSS_FILTER.vector_source_raster_targets",
    "APP.OPTIONS.CROSS_FILTER.vector_source_point_cloud_targets",
    "APP.OPTIONS.UI_RESPONSIVENESS.expression_debounce_ms", "APP.DOCKWIDGET.LANGUAGE",
    "APP.OPTIONS.FILTERING.enabled", "APP.OPTIONS.EXPORTING.enabled",
    "APP.DOCKWIDGET.EXPLORING_TOOLS.vector_hidden", "APP.DOCKWIDGET.EXPLORING_TOOLS.raster_hidden",
    "APP.DOCKWIDGET.EXPLORING_TOOLS.point_cloud_hidden",
    "APP.DOCKWIDGET.MARGIN_TOOLS.features_margin_hidden", "APP.DOCKWIDGET.MARGIN_TOOLS.raster_margin_hidden",
    "APP.DOCKWIDGET.MARGIN_TOOLS.cloud_margin_hidden",
})
# Read once, when the panel is built (the AGENT section goes after restarting QGIS).
ON_RESTART = frozenset({"APP.DOCKWIDGET.DOCK_POSITION", "APP.OPTIONS.AGENT.enabled"})
EFFECT_NOW, EFFECT_NEXT_USE, EFFECT_RESTART = "now", "next use", "after restarting QGIS"
MAX_CHANGES = 10
# The setup asked to the user (core/agent/setup_wizard.py): every answer is the user's own, in one card.
MAX_USER_CHANGES = 60
MAX_TEXT = 500
# A number without a maximum in the schema stays within what a Qt integer and a timeout can hold.
MAX_NUMBER = 2_147_483_647


def refusal(setting: Setting) -> str:
    """Why the agent may not change ``setting``; "" when it may."""
    if setting.path == AGENT_SECTION or setting.path.startswith(AGENT_SECTION + "."):
        return (f"{setting.path} is a setting of the agent itself: only the user changes it, in the configuration "
                f"tree ({setting.where}). Tell them where; do not change it another way.")
    if setting.private:
        return f"{setting.path} holds a name or a path of this machine: only the user sets it ({setting.where})."
    if setting.path in BY_HAND:
        return (f"{setting.path} makes FilterMate delete views and tables of a database when it closes: only the user "
                f"turns it on or off, in the configuration tree ({setting.where}). Tell them where and what it does.")
    return ""


def effect(path: str) -> str:
    return EFFECT_NOW if path in LIVE else EFFECT_RESTART if path in ON_RESTART else EFFECT_NEXT_USE


def checked_value(setting: Setting, value: Any) -> Any:
    """``value`` as ``setting`` takes it; ``ValueError`` saying what it may hold otherwise."""
    if setting.choices is not None:
        for choice in setting.choices:
            if value == choice and type(value) is type(choice):
                return choice
        if isinstance(value, str):  # a choice written in another case
            for choice in setting.choices:
                if isinstance(choice, str) and choice.lower() == value.strip().lower():
                    return choice
        raise ValueError(f"{setting.path} takes one of {json.dumps(list(setting.choices), ensure_ascii=False)}, "
                         f"not {json.dumps(value, ensure_ascii=False)}")
    if setting.names is not None:  # text naming some of a list (the buttons of the EXPLORING rail to hide)
        if not isinstance(value, str) or len(value) > MAX_TEXT:
            raise ValueError(f"{setting.path} takes names separated by commas, or nothing")
        words = [w for w in ("_".join(part.lower().replace("-", " ").split()) for part in
                             value.replace(";", ",").replace("\n", ",").split(",")) if w]
        wrong = [w for w in dict.fromkeys(words) if w not in setting.names]
        if wrong:
            raise ValueError(f"{setting.path} takes names among {json.dumps(list(setting.names))}, not "
                             f"{json.dumps(wrong)}")
        return ", ".join(name for name in setting.names if name in words)
    default = setting.default
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{setting.path} takes true or false")
        return value
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{setting.path} takes a number")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{setting.path} takes a finite number")
        maximum = setting.maximum if setting.maximum is not None else MAX_NUMBER
        if isinstance(default, int):
            if isinstance(value, float) and not value.is_integer():
                raise ValueError(f"{setting.path} takes a whole number")
            number: Any = int(value)
        else:
            try:
                number = float(value)
            except OverflowError:  # a whole number of hundreds of digits (a profile, a model): out of range,
                number = math.inf if value > 0 else -math.inf  # said by the bound it passes, below
        if setting.minimum is not None and number < setting.minimum:
            raise ValueError(f"{setting.path} is {setting.minimum} at least")
        if number > maximum:
            raise ValueError(f"{setting.path} is {maximum} at most")
        if setting.minimum is None and number < 0:
            raise ValueError(f"{setting.path} is not negative")
        # A size, a delay or a timeout whose default is positive: 0 would divide by zero or time out at once.
        if setting.minimum is None and number == 0 and default > 0:
            raise ValueError(f"{setting.path} is more than 0")
        return number
    if isinstance(default, str):
        if not isinstance(value, str) or len(value) > MAX_TEXT or any(ord(char) < 32 for char in value):
            raise ValueError(f"{setting.path} takes one line of text, {MAX_TEXT} characters at most")
        return value
    raise ValueError(f"{setting.path} is not a setting the agent changes")


def plan(settings: Sequence[Setting], changes: Sequence[Dict[str, Any]], *,
         by_user: bool = False) -> List[Dict[str, Any]]:
    """The changes asked, checked: ``[{path, where, before, after, effect}]``, one per setting (the last value
    asked wins; ``before == after`` when it already holds it); ``ValueError`` listing every problem when one is
    wrong (nothing is changed then).

    ``by_user``: the changes are the answers of the user to the setup, no model chose them: the settings of the
    agent itself are theirs to change (never a private one), up to ``MAX_USER_CHANGES``."""
    if not changes:
        raise ValueError("no change given")
    limit = MAX_USER_CHANGES if by_user else MAX_CHANGES
    if len(changes) > limit:
        raise ValueError(f"{limit} changes at most in one call")
    by_path = {item.path.upper(): item for item in settings}
    problems: List[str] = []
    planned: Dict[str, Dict[str, Any]] = {}
    for change in changes:
        path = str(change.get("path", "")).strip()
        setting = by_path.get(path.upper())
        if setting is None:
            try:
                setting = by_path[get(settings, path)["path"].upper()]
            except LookupError as exc:
                problems.append(str(exc))
                continue
        why = refusal(setting) if not (by_user and not setting.private) else ""
        if why:
            problems.append(why)
            continue
        try:
            value = checked_value(setting, change.get("value"))
        except ValueError as exc:
            problems.append(str(exc))
            continue
        planned[setting.path] = {"path": setting.path, "where": setting.where, "before": setting.value,
                                 "after": value, "effect": effect(setting.path)}
    if problems:
        raise ValueError("Nothing changed. " + " ".join(problems))
    return list(planned.values())


def leaf_values(config: Dict[str, Any], paths: Iterable[str]) -> Dict[str, Any]:
    """The values of ``paths`` in a configuration (wrapped or raw leaves); a missing one is left out."""
    values = {}
    for path in paths:
        found, value = _current(config, path.split("."))
        if found:
            values[path] = value
    return values


def set_leaf(config: Dict[str, Any], path: str, value: Any, default: Optional[Dict[str, Any]] = None) -> None:
    """Write ``value`` at ``path`` of a configuration in place, keeping a wrapped leaf wrapped.

    A leaf missing there is copied from ``default`` first (its description, choices and bounds): the configuration
    tree shows a bare ``{"value": ...}`` as a section, not as a setting. ``ValueError`` when a section on the way
    is not an object."""
    keys = path.split(".")
    node, model = config, default
    for key in keys[:-1]:
        node = node.setdefault(key, {})
        model = model.get(key) if isinstance(model, dict) else None
        if not isinstance(node, dict):
            raise ValueError(f"{path}: {key} is not a section")
    leaf = node.get(keys[-1])
    if isinstance(leaf, dict) and "value" in leaf:
        leaf["value"] = value
    elif leaf is None or isinstance(leaf, dict):
        template = model.get(keys[-1]) if isinstance(model, dict) else None
        base = copy.deepcopy(template) if isinstance(template, dict) and "value" in template else {}
        node[keys[-1]] = {**base, **(leaf or {}), "value": value}
    else:
        node[keys[-1]] = value


def _cell(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else (value or "(empty)")
    return text.replace("|", "\\|")


def reference_markdown(settings: Iterable[Setting]) -> str:
    """The reference of every setting, generated from ``config.default.json`` (``scripts/export_config_reference.py``)."""
    lines = ["# FilterMate — settings reference", "",
             "> Generated from `config/config.default.json` by `scripts/export_config_reference.py`: do not edit by "
             "hand. Each setting is edited in the configuration tree of the panel (Settings), or by the AGENT, which "
             "reads them with `describe_settings` and `get_setting`.", ""]
    current = None
    for item in settings:
        if item.section != current:
            current = item.section
            lines += ["", f"## {item.where.rsplit(' > ', 1)[0]}", "", f"`{item.section}`", ""]
            if item.section_note:
                lines += [item.section_note, ""]
            lines += ["| Setting | Default | Allowed | Description |", "|---|---|---|---|"]
        allowed = ""
        if item.choices is not None:
            allowed = ", ".join(_cell(choice) for choice in item.choices)
        elif item.names is not None:
            allowed = "names among " + ", ".join(_cell(name) for name in item.names)
        elif item.minimum is not None or item.maximum is not None:
            allowed = f"{_cell(item.minimum) if item.minimum is not None else ''}–" \
                      f"{_cell(item.maximum) if item.maximum is not None else ''}"
        default = PRIVATE_EMPTY if item.private and item.default in (None, "") else _cell(item.default)
        lines.append(f"| `{item.path.rsplit('.', 1)[-1]}` | {default} | {allowed} | "
                     f"{item.description.replace('|', '/')} |")
    return "\n".join(lines).replace("\n\n\n", "\n\n") + "\n"
