# -*- coding: utf-8 -*-
"""Sections of the dock, shared by its rails, stacks and detached panels.

This module has no Qt dependency. Views keep existing users of the section constants
in step with additions, changes and removals made during the lifetime of the dock.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Optional, Tuple, Union


@dataclass(frozen=True)
class Section:
    """The name, icon and stack of a plugin section or a project's custom tab."""

    key: str
    title: str
    icon: str
    stack: str
    custom: bool = False


PLUGIN_SECTIONS: Tuple[Section, ...] = (
    Section("agent", "AGENT", "agent", "top"),
    Section("exploring", "EXPLORING", "zoom", "top"),
    Section("filtering", "FILTERING", "filter", "bottom"),
    Section("exporting", "EXPORTING", "export", "bottom"),
    Section("configuration", "CONFIGURATION", "settings", "bottom"),
)


class SectionRegistry:
    """Plugin sections in their fixed order, followed by custom sections in project order."""

    def __init__(self, sections: Iterable[Section]) -> None:
        self._sections: dict[str, Section] = {}
        for section in sections:
            self.add(section)

    def keys(self, stack: Optional[str] = None, custom: Optional[bool] = None) -> Tuple[str, ...]:
        """Keys in order, optionally restricted to a stack or an origin."""
        return tuple(section.key for section in self._ordered()
                     if (stack is None or section.stack == stack) and (custom is None or section.custom == custom))

    def _ordered(self) -> Tuple[Section, ...]:
        sections = tuple(self._sections.values())
        return tuple(section for section in sections if not section.custom) + tuple(section for section in sections if section.custom)

    def get(self, key: str) -> Optional[Section]:
        return self._sections.get(key)

    @staticmethod
    def _validate(section: Section) -> None:
        if not section.key:
            raise ValueError("A section needs a key.")
        if section.stack not in ("top", "bottom"):
            raise ValueError("A section belongs to the top or bottom stack.")

    def add(self, section: Section) -> None:
        """Register a section once, refusing an invalid stack."""
        self._validate(section)
        if section.key in self._sections:
            raise ValueError(f"Section already registered: {section.key}")
        self._sections[section.key] = section

    def _custom(self, key: str) -> Section:
        section = self.get(key)
        if section is None:
            raise ValueError(f"Unknown section: {key}")
        if not section.custom:
            raise ValueError(f"The plugin section cannot be changed: {key}")
        return section

    def remove(self, key: str) -> None:
        """Remove a custom section; removing an absent section is harmless."""
        if key in self._sections:
            self._custom(key)
            del self._sections[key]

    def change(self, key: str, title: Optional[str] = None, stack: Optional[str] = None,
               icon: Optional[str] = None) -> None:
        """Replace the supplied fields of a custom section, after validating them."""
        section = self._custom(key)
        changes = {name: value for name, value in (("title", title), ("stack", stack), ("icon", icon)) if value is not None}
        changed = replace(section, **changes)
        self._validate(changed)
        self._sections[key] = changed

    def reorder(self, keys: Sequence[str]) -> None:
        """Order custom sections; retain unmentioned sections and the plugin's order."""
        ordered = dict.fromkeys(key for key in keys if key in self._sections and self._sections[key].custom)
        ordered.update(dict.fromkeys(self.keys(custom=True)))
        sections = [self._sections[key] for key in self.keys(custom=False)]
        sections.extend(self._sections[key] for key in ordered)
        self._sections = {section.key: section for section in sections}


REGISTRY = SectionRegistry(PLUGIN_SECTIONS)


class KeysView(Sequence):
    """A live tuple-like view, for code that previously read section key constants."""

    def __init__(self, stack: Optional[str] = None, registry: SectionRegistry = REGISTRY) -> None:
        self._stack, self._registry = stack, registry

    def _keys(self) -> Tuple[str, ...]:
        return self._registry.keys(stack=self._stack)

    def __len__(self) -> int:
        return len(self._keys())

    def __iter__(self):
        return iter(self._keys())

    def __getitem__(self, index: Union[int, slice]):
        return self._keys()[index]

    def __eq__(self, other):
        if isinstance(other, KeysView):
            other = other._keys()
        return self._keys() == other

    def __add__(self, other):
        return self._keys() + other

    def __radd__(self, other):
        return other + self._keys()


class FieldView(Mapping):
    """A live read-only key-to-field mapping of the sections of a registry."""

    def __init__(self, field: str, registry: SectionRegistry = REGISTRY) -> None:
        if field not in Section.__dataclass_fields__:
            raise ValueError(f"Unknown section field: {field}")
        self._field, self._registry = field, registry

    def __len__(self) -> int:
        return len(self._registry.keys())

    def __iter__(self):
        return iter(self._registry.keys())

    def __getitem__(self, key: str):
        section = self._registry.get(key)
        if section is None:
            raise KeyError(key)
        return getattr(section, self._field)
