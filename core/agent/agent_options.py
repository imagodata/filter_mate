# -*- coding: utf-8 -*-
"""The options of the agent turned on or off from the agent itself: the sources and connectors ticked, the
model (2026-11-16).

Plain Python. The menu of the AGENT panel and the tools of the chat change them the same way
(ui/controllers/agent_chat_controller.py, apply_agent_options). Turning off only narrows what the agent reaches;
turning on widens it, and is asked to the user (core/agent/permissions.py). The account, the consent to send data to
FilterMate Cloud, the autonomy and the rules of the tools are never changed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

from .sources import Source, all_sources, source_group

# The one service of the agent, by its name: what agent_options answers for the ``provider`` of its schema.
PROVIDER = "FilterMate Cloud"
# The descriptions of the three tools still name an MCP server of the plugin, which it no longer has (2026-12-26): the
# answer keeps the key they announce, always false, and a call about it alone is told.
NO_MCP_SERVER = "FilterMate has no MCP server of its own. Name the sources or the connectors (ids from agent_options)."


@dataclass(frozen=True)
class Change:
    """What to change: sources to tick and to untick, another model ("": unchanged).
    ``by_agent``: queued by a tool of the chat during a request (about the project then open), not clicked."""

    sources_on: Tuple[str, ...] = ()
    sources_off: Tuple[str, ...] = ()
    model: str = ""
    by_agent: bool = False


def options_view(sources: Sequence[Source], enabled_ids: Sequence[str]) -> Dict[str, Any]:
    """What agent_options answers."""
    on = set(enabled_ids)
    known = {source.id: source for source in all_sources(())}
    return {"provider": PROVIDER, "providers": [PROVIDER],
            "sources": [{"id": source.id, "title": source.title, "group": source_group(source), "on": source.id in on,
                         'kind': source.kind, 'origin': source.origin,
                         # Only bundled public metadata: custom notes and database connection details stay local.
                         'description': source.note if source == known.get(source.id) else ''}
                        for source in sources],
            "mcp_server": False}


def _known(sources: Sequence[Source], ids: Sequence[str]) -> List[str]:
    names = {source.id for source in sources}
    missing = [source_id for source_id in ids if source_id not in names]
    if missing:
        raise ValueError(f"No source {', '.join(missing)}: use the ids agent_options lists.")
    return list(dict.fromkeys(ids))


def plan_off(sources: Sequence[Source], enabled_ids: Sequence[str],
             ids: Sequence[str]) -> Tuple[Change, Dict[str, Any]]:
    """The sources to untick among ``ids`` (those ticked)."""
    wanted = _known(sources, ids)
    off = tuple(source_id for source_id in wanted if source_id in enabled_ids)
    answer: Dict[str, Any] = {"turned_off": list(off), "already": [source_id for source_id in wanted if source_id not in off]}
    return Change(sources_off=off), answer


def plan_on(sources: Sequence[Source], enabled_ids: Sequence[str], ids: Sequence[str],
            provider: str) -> Tuple[Change, Dict[str, Any]]:
    """The sources to tick among ``ids`` (those not ticked). ``provider``: the one the model names, "" for none; the
    agent has a single one."""
    wanted = _known(sources, ids)
    on = tuple(source_id for source_id in wanted if source_id not in enabled_ids)
    answer: Dict[str, Any] = {"turned_on": list(on), "already": [source_id for source_id in wanted if source_id not in on]}
    if provider:
        if provider != PROVIDER:
            raise ValueError(f"No provider {provider}: the agent works with {PROVIDER} only.")
        answer["already"].append(provider)
    return Change(sources_on=on), answer


def apply_change(enabled_ids: Tuple[str, ...], change: Change) -> Tuple[str, ...]:
    """The ids ticked once ``change`` is made: their order kept, the new ones at the end."""
    kept = tuple(source_id for source_id in enabled_ids if source_id not in change.sources_off)
    return kept + tuple(source_id for source_id in change.sources_on if source_id not in kept)
