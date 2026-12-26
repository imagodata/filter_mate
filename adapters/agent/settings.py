# -*- coding: utf-8 -*-
"""The settings of the agent, and the session of its FilterMate Cloud account in the authentication database of QGIS.

The session is never written in a settings or configuration file.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Optional, Tuple

from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsSettings
from qgis.PyQt.QtCore import QCoreApplication

from ...core.agent.cloud_session import Session, service_url
from ...core.agent.cloud_usage import output_limits, sales_closed
from ...core.agent.mcp_shared import DEFAULT_PORT
from ...core.agent.permissions import clean_rules, clean_standing
from ...core.agent.providers import CLOUD_URL
from ...core.agent.providers.base import ProviderConfig
from ...core.agent.providers.effort import effective_effort, effort_levels
from ...core.agent import haiku_optimization
from ...core.agent.served import CLOUD_ONLY

logger = logging.getLogger("FilterMate.agent")

_PREFIX = "filter_mate/agent/"
_METHOD = "Basic"
_KEY_FIELD = "password"
_AUTH_NAME = "FilterMate agent key"
_KEY_USER = "filtermate-agent"  # the user name FilterMate sets on the configurations it makes
# What the settings, the efforts and the conversations saved with FilterMate Cloud are marked with. Earlier versions had
# other providers: what they saved under another mark is never read as the Cloud's.
CLOUD_PRESET = "filtermate_cloud"
MAX_TOKENS = 16000  # the longest answer asked while the service does not say its own limit


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


class KeyStoreError(RuntimeError):
    """The key could not be stored or read; the message is for the user."""


def target_of(base_url: str) -> str:
    """The server a session and a consent are for: the official service without an address."""
    return base_url.strip().rstrip("/") or CLOUD_URL


@dataclass(frozen=True)
class AgentSettings:
    """What the user chose. ``base_url`` empty means the official service of FilterMate Cloud."""

    model: str = ""
    base_url: str = ""
    consent: bool = False
    send_values: bool = True
    # Sources the agent may use (core.agent.sources) and the ones the user added, as JSON. None enabled by default.
    enabled_sources: Tuple[str, ...] = ()
    custom_sources: str = "[]"
    authcfg: str = ""
    # Where the consent was given and the session was opened: neither follows a change of address.
    consent_target: str = ""
    key_target: str = ""
    # The MCP server of the plugin: off until the user turns it on. The token is not the session of the account: it is
    # copied in the configuration of the client anyway, and reading it must not ask for the master password at startup.
    mcp_enabled: bool = False
    mcp_port: int = DEFAULT_PORT
    mcp_token: str = field(default="", repr=False)
    # Expert mode: the agent may run Python code in QGIS, shown in full and confirmed at each run. Off by default.
    expert_python: bool = False
    # Exceptions of the Tools tab, as JSON {tool: "ask" | "allow" | "never"}: they override the level for that tool.
    tool_rules: str = "{}"
    # Families of tools (core/agent/families.py): the tools of a task offered once its skill is loaded. On by default
    # since lot A (the connectors come the same way); saved under its own key: the old one, "tool_families", held an
    # "off" that every saved profile carried without the user having chosen it.
    tool_families: bool = True
    # Opt-in specialization for the supported Haiku model only; the other models keep their defaults.
    haiku_optimized: bool = False
    # The notes kept from one project to the next (core/agent/memory.py) go with the requests. On by default: empty,
    # it sends nothing, and nothing enters it that the user did not write or accept (decided 2026-11-22).
    memory: bool = True
    # The requests of every project, kept on this computer for the tab "All projects" of the history
    # (core/agent/request_log.py). Off: nothing is recorded any more (audit of 2026-11-24: the log is in clear in
    # the settings of QGIS, with no way to turn it off).
    keep_request_history: bool = True

    # "Never ask again" (2026-11-30), as JSON: a list of ``core.agent.permissions.standing_key`` (a tool, a file of this
    # computer or the host of an address added with add_layer). For the chat only: recipes and the MCP server of the
    # plugin read the exceptions by tool, never this list.
    standing: str = "[]"

    @property
    def optimized_haiku(self) -> bool:
        return self.haiku_optimized and haiku_optimization.supported(self.model)

    @property
    def standing_keys(self) -> list:
        try:
            return clean_standing(json.loads(self.standing or "[]"))
        except (ValueError, RecursionError):
            return []

    @property
    def rules(self) -> dict:
        try:
            return clean_rules(json.loads(self.tool_rules or "{}"))
        except (ValueError, RecursionError):
            return {}

    @property
    def target(self) -> str:
        return target_of(self.base_url)

    @property
    def has_consent(self) -> bool:
        return self.consent and self.consent_target == self.target

    @property
    def has_key(self) -> bool:
        return bool(self.authcfg) and self.key_target == self.target

    @property
    def ready(self) -> bool:
        """Complete enough to send a request (the session itself is only read when one is sent)."""
        return self.has_consent and bool(self.model) and self.has_key


def _enabled_sources(settings) -> Tuple[str, ...]:
    raw = settings.value(_PREFIX + "enabled_sources", "")
    if not raw:  # the single switch of the first version
        return ("datagouv", "opendatasoft") if settings.value(_PREFIX + "open_data", False, type=bool) else ()
    try:
        value = json.loads(str(raw))
    except (ValueError, RecursionError):
        return ()
    return tuple(str(item) for item in value) if isinstance(value, list) else ()


def sources_configured() -> bool:
    """Whether the Sources tab was ever saved (the ``enabled_sources`` key written).

    The REST/MCP source gate (``filtermate_api.source_gate``) only refuses unticked sources once the user
    configured them: until then the previous behavior (open data reachable) is kept, so existing setups keep
    working until they opt in.
    """
    try:
        return bool(QgsSettings().contains(_PREFIX + "enabled_sources"))
    except Exception:
        return False


def _port(value) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1024 <= port <= 65535 else DEFAULT_PORT


# Keys of the free quota (removed in 5.1): the token of its relay stays in a profile that used it.
_FORMER_KEYS = ("free_token", "free_token_target")


def _forget_former_keys(settings) -> None:
    for name in _FORMER_KEYS:
        if settings.contains(_PREFIX + name):
            settings.remove(_PREFIX + name)


def _origin_key(name: str, origin: str) -> str:
    return _PREFIX + name + '/' + hashlib.sha256(service_url(origin).encode('utf-8')).hexdigest()


def _cloud_ref_key(origin: str) -> str:
    return _origin_key('cloud_auth', origin)


def cloud_ref(origin: str) -> str:
    """Resolve a reference without unlocking QGIS. An empty stored reference records a sign-out."""
    try:
        name = _cloud_ref_key(origin)
    except ValueError:
        return ''
    settings = QgsSettings()
    if settings.contains(name):
        return str(settings.value(name, '') or '')
    if (settings.value(_PREFIX + 'preset', '') == CLOUD_PRESET
            and settings.value(_PREFIX + 'key_target', '') == origin
            and target_of(str(settings.value(_PREFIX + 'base_url', '') or '')) == origin):
        return str(settings.value(_PREFIX + 'authcfg', '') or '')
    return ''


def set_cloud_ref(origin: str, authcfg: str) -> None:
    QgsSettings().setValue(_cloud_ref_key(origin), authcfg)


def _announced(origin: str) -> dict:
    try:
        value = json.loads(str(QgsSettings().value(_origin_key('cloud_service', origin), '{}') or '{}'))
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def remember_service(origin: str, document: Any) -> None:
    """Keep what the service says of itself in ``document`` (the account, its usage, the public document), for the
    requests that follow; what it does not say this time stays as it was."""
    known = _announced(origin)
    limits, closed = output_limits(document), sales_closed(document)
    said = dict(known, **({} if limits is None else {'max_output_tokens': {**(output_limits(known) or {}), **limits}}),
                **({} if closed is None else {'sales_closed': closed}))
    if said != known:
        QgsSettings().setValue(_origin_key('cloud_service', origin), json.dumps(said))


def sales_are_closed(origin: str) -> bool:
    """Whether the service last said it has no plan to sell to the account; False when it never said."""
    return _announced(origin).get('sales_closed') is True


def load_settings() -> AgentSettings:
    settings = QgsSettings()
    _forget_former_keys(settings)
    # A model and an address saved with another provider by an earlier version are not the Cloud's: the session of the
    # account must never go to that address.
    ours = settings.value(_PREFIX + "preset", "") == CLOUD_PRESET
    base_url = str(settings.value(_PREFIX + "base_url", "") or "") if ours else ""
    target = target_of(base_url)
    authcfg = cloud_ref(target)
    return AgentSettings(
        model=str(settings.value(_PREFIX + "model", "") or "") if ours else "",
        base_url=base_url,
        consent=settings.value(_PREFIX + "consent", False, type=bool),
        send_values=settings.value(_PREFIX + "send_values", True, type=bool),
        enabled_sources=_enabled_sources(settings),
        custom_sources=str(settings.value(_PREFIX + "custom_sources", "[]") or "[]"),
        authcfg=authcfg,
        consent_target=str(settings.value(_PREFIX + "consent_target", "") or ""),
        key_target=target if authcfg else "",
        # The plugin of FilterMate Cloud has no MCP server of its own: what a fuller copy saved stays, unused.
        mcp_enabled=settings.value(_PREFIX + "mcp_enabled", False, type=bool) and not CLOUD_ONLY,
        mcp_port=_port(settings.value(_PREFIX + "mcp_port", DEFAULT_PORT)),
        mcp_token=str(settings.value(_PREFIX + "mcp_token", "") or ""),
        expert_python=settings.value(_PREFIX + "expert_python", False, type=bool),
        tool_rules=str(settings.value(_PREFIX + "tool_rules", "{}") or "{}"),
        standing=str(settings.value(_PREFIX + "standing", "[]") or "[]"),
        tool_families=settings.value(_PREFIX + "offer_tools_by_task", True, type=bool),
        haiku_optimized=settings.value(_PREFIX + "haiku_optimized", False, type=bool),
        memory=settings.value(_PREFIX + "memory", True, type=bool),
        keep_request_history=settings.value(_PREFIX + "keep_request_history", True, type=bool))


def save_settings(values: AgentSettings) -> None:
    settings = QgsSettings()
    if settings.value(_PREFIX + 'preset', '') == CLOUD_PRESET:
        # The reference an earlier version kept beside the address goes to its own place before it is erased below.
        origin = target_of(str(settings.value(_PREFIX + 'base_url', '') or ''))
        legacy = cloud_ref(origin)
        if legacy:
            set_cloud_ref(origin, legacy)
    settings.setValue(_PREFIX + "preset", CLOUD_PRESET)
    settings.setValue(_PREFIX + "model", values.model)
    settings.setValue(_PREFIX + "base_url", values.base_url)
    settings.setValue(_PREFIX + "consent", values.consent)
    settings.setValue(_PREFIX + "send_values", values.send_values)
    settings.setValue(_PREFIX + "expert_python", values.expert_python)
    settings.setValue(_PREFIX + "offer_tools_by_task", values.tool_families)
    settings.setValue(_PREFIX + "haiku_optimized", values.haiku_optimized)
    settings.setValue(_PREFIX + "enabled_sources", json.dumps(list(values.enabled_sources)))
    settings.setValue(_PREFIX + "custom_sources", values.custom_sources)
    settings.setValue(_PREFIX + "authcfg", "")  # the reference to the session has its own place (set_cloud_ref)
    settings.setValue(_PREFIX + "consent_target", values.consent_target)
    settings.setValue(_PREFIX + "key_target", "")
    if not CLOUD_ONLY:  # the Cloud copy has no MCP server: what a fuller copy saved stays for it
        settings.setValue(_PREFIX + "mcp_enabled", values.mcp_enabled)
        settings.setValue(_PREFIX + "mcp_port", values.mcp_port)
        settings.setValue(_PREFIX + "mcp_token", values.mcp_token)
    settings.setValue(_PREFIX + "tool_rules", json.dumps(values.rules, sort_keys=True))
    settings.setValue(_PREFIX + "standing", json.dumps(values.standing_keys))
    settings.setValue(_PREFIX + "memory", values.memory)
    settings.setValue(_PREFIX + "keep_request_history", values.keep_request_history)


def _auth_manager():
    manager = QgsApplication.authManager()
    if manager is None or manager.isDisabled():
        raise KeyStoreError(_tr("The QGIS authentication database is not available."))
    if not manager.setMasterPassword(True):
        raise KeyStoreError(_tr("The QGIS master password is needed to use the stored key."))
    return manager


def store_key(key: str, authcfg: str = "") -> str:
    """Store ``key``, replacing the one of ``authcfg`` if any; the id to keep in the settings.

    Raises:
        KeyStoreError: With the reason.
    """
    manager = _auth_manager()
    config = QgsAuthMethodConfig(_METHOD)
    config.setName(_AUTH_NAME)
    config.setConfig("username", _KEY_USER)
    config.setConfig(_KEY_FIELD, key)
    if authcfg and authcfg in manager.configIds():
        config.setId(authcfg)
        result = manager.updateAuthenticationConfig(config)
        if result is False or (isinstance(result, tuple) and not result[0]):
            raise KeyStoreError(_tr("The key could not be stored."))
        return authcfg
    result = manager.storeAuthenticationConfig(config)
    stored = result[1] if isinstance(result, tuple) and len(result) > 1 else config
    ok = result[0] if isinstance(result, tuple) else result
    if not ok or not stored.id():
        raise KeyStoreError(_tr("The key could not be stored."))
    return stored.id()


def read_key(authcfg: str) -> str:
    """The stored key, "" when there is none.

    Raises:
        KeyStoreError: The database is locked or unavailable.
    """
    if not authcfg:
        return ""
    manager = _auth_manager()
    if authcfg not in manager.configIds():
        return ""
    config = QgsAuthMethodConfig()
    result = manager.loadAuthenticationConfig(authcfg, config, True)
    if isinstance(result, tuple):
        ok, config = result[0], result[1]
    else:
        ok = result
    if not ok:
        raise KeyStoreError(_tr("The stored key could not be read."))
    return config.config(_KEY_FIELD)


def delete_own_key(authcfg: str) -> bool:
    """Delete ``authcfg`` when it is a configuration FilterMate made for a key (its name, its method and the user
    name it sets); True when it went.

    Raises:
        KeyStoreError: The database is locked or unavailable.
    """
    if not authcfg:
        return False
    manager = _auth_manager()
    listed = manager.availableAuthMethodConfigs().get(authcfg)
    if listed is None or listed.name() != _AUTH_NAME or listed.method() != _METHOD:
        return False  # the user's own configuration, or one of another plugin: not ours to delete
    config = QgsAuthMethodConfig()
    result = manager.loadAuthenticationConfig(authcfg, config, True)
    loaded, config = (result[0], result[1]) if isinstance(result, tuple) else (result, config)
    if not loaded or config.config("username") != _KEY_USER:
        return False
    return bool(manager.removeAuthenticationConfig(authcfg))


def provider_config(values: AgentSettings, key: Optional[str]) -> ProviderConfig:
    """What a request is sent with; ``key``: the session as it is stored."""
    session = Session.load(key or '', values.target)
    if session.expired():
        raise ValueError(_tr('Sign in to FilterMate Cloud again'))
    optimized = values.optimized_haiku
    effort = read_effort(values)
    return ProviderConfig(model=values.model, base_url=values.target, api_key=session.access_token,
                          max_tokens=output_limit(values) or MAX_TOKENS, effort=effort if optimized or effort else None,
                          haiku_optimized=optimized)


def output_limit(values: AgentSettings) -> Optional[int]:
    """The longest answer of this model, in tokens: the limit of the service, or the one of the Haiku profile when it is
    lower; None while the service does not say."""
    limit = (output_limits(_announced(values.target)) or {}).get(values.model)
    return min(limit, haiku_optimization.MAX_OUTPUT_TOKENS) if limit and values.optimized_haiku else limit


def effort_choices(values: AgentSettings) -> Tuple[str, ...]:
    """The levels of effort offered for this model: those whose reasoning leaves room for an answer."""
    return effort_levels(values.model, output_limit(values))


def _effort_key(values: AgentSettings) -> str:
    return json.dumps([CLOUD_PRESET, values.target, values.model], separators=(',', ':'))


def _effort_preferences() -> dict:
    try:
        value = json.loads(str(QgsSettings().value(_PREFIX + 'effort_by_model', '{}') or '{}'))
        return value if isinstance(value, dict) else {}
    except (ValueError, RecursionError):
        return {}


def read_effort(values: AgentSettings) -> str:
    """The effort in use for this model and server."""
    saved = _effort_preferences().get(_effort_key(values))
    return effective_effort(values.model, saved, haiku_optimized=values.optimized_haiku, limit=output_limit(values))


def write_effort(values: AgentSettings, effort: str) -> None:
    """Keep a supported choice, including Automatic when the Haiku profile supplies its own default."""
    if effort and effort not in effort_choices(values):
        raise ValueError('Unsupported reasoning effort for this model')
    preferences = _effort_preferences()
    key = _effort_key(values)
    if effort or values.optimized_haiku:
        preferences[key] = effort
    else:
        preferences.pop(key, None)
    QgsSettings().setValue(_PREFIX + 'effort_by_model', json.dumps(preferences, ensure_ascii=False))


def read_posture() -> str:
    """The mode of the agent picked under the line of the chat (core/agent/postures.py), Act by default.

    Saved as an older version reads it, the legacy mode beside the level of autonomy: since 5.1.4 the level is no
    setting of its own, only the half of that pair which tells Act from Auto. A profile of 5.1.3 or before migrates
    by what its pair did (Act at the autonomous level is Auto), without writing anything: the same pair always gives
    the same mode, however often it is read.
    """
    from ...core.agent.postures import posture_from_saved
    settings = QgsSettings()
    return posture_from_saved(settings.value(_PREFIX + "mode", ""), settings.value(_PREFIX + "autonomy", ""))


def write_posture(posture: str) -> None:
    """Keep the mode picked: the pair ``read_posture`` reads back, the nearest behavior for an older version."""
    from ...core.agent.postures import saved_pair
    mode, level = saved_pair(posture)
    settings = QgsSettings()
    settings.setValue(_PREFIX + "mode", mode)
    settings.setValue(_PREFIX + "autonomy", level)


def read_designer_mode() -> bool:
    return QgsSettings().value(_PREFIX + 'designer_mode', False, type=bool) is True


def write_designer_mode(enabled: bool) -> None:
    QgsSettings().setValue(_PREFIX + 'designer_mode', bool(enabled))
