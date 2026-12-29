# -*- coding: utf-8 -*-
"""The settings of the agent, and the session of its FilterMate Cloud account in the authentication database of QGIS.

The session is never written in a settings or configuration file.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsSettings
from qgis.PyQt.QtCore import QCoreApplication, QUrl

from ...core.agent.cloud_session import Session, service_url
from ...core.agent.cloud_usage import (
    AUTOMATIC_MODEL, KEPT, Balance, account_models, balance_kept, model_choices, offers_full, output_limits,
    plan_of_models, sales_closed,
)
from ...core.agent.permissions import clean_rules, clean_standing
from ...core.agent.providers import CLOUD_URL
from ...core.agent.providers.base import ProviderConfig
from ...core.agent.providers.effort import effective_effort, effort_levels
from ...core.agent import haiku_optimization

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
    # « Automatic » was chosen: FilterMate Cloud chooses the model, while the account says it can (``chooses_model``).
    # ``model`` stays a real name, which answers when it does not.
    model_auto: bool = False

    # "Never ask again" (2026-11-30), as JSON: a list of ``core.agent.permissions.standing_key`` (a tool, a file of this
    # computer or the host of an address added with add_layer). For the chat only: recipes read the
    # exceptions by tool, never this list.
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


# Keys of the free quota (removed in 5.1) and of the MCP server the plugin had until 2026-12-26: their tokens stayed in a
# profile that used them.
_FORMER_KEYS = ("free_token", "free_token_target", "mcp_enabled", "mcp_port", "mcp_token")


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


# The pages of the service its public document may name (``legal``), in the order they are shown.
LEGAL_PAGES = ('terms', 'privacy', 'notice')
MAX_LEGAL_ADDRESS = 300


def _legal_address(value: Any) -> bool:
    """Whether ``value`` is a whole https address to show and open: no credentials, no blank, not too long."""
    if not isinstance(value, str) or len(value) > MAX_LEGAL_ADDRESS \
            or any(char <= ' ' or char.isspace() or char in '<>"\\' for char in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port  # raises for a port that is no number
    except ValueError:
        return False
    return parts.scheme == 'https' and bool(parts.hostname) and '@' not in parts.netloc and QUrl(value).isValid()


def _legal_pages(document: Any) -> dict:
    said = document.get('legal') if isinstance(document, dict) else None
    return {page: said[page] for page in LEGAL_PAGES if _legal_address(said.get(page))} if isinstance(said, dict) else {}


def legal_links(origin: str) -> list:
    """``(page, address)`` of the legal pages the public document of the service at ``origin`` named, with or without a
    session: the agreement is asked before the sign-in, and names these terms. That document is read when a sign-in
    starts; before the first one at an address nothing is known, and nothing is asked of the service to know it."""
    kept = _announced(origin).get('legal')
    return list(_legal_pages({'legal': kept}).items())


def remember_service(origin: str, document: Any, account: str = '') -> None:
    """Keep what the service says of itself in ``document`` (the account, its usage, the public document), for the
    requests that follow; what it does not say this time stays as it was.

    ``account``: the reference of the session it was read with (``GET /v1/me``, ``GET /v1/usage``). The units and the
    models it says are kept too, with the time of the reading, for that account alone."""
    known = _announced(origin)
    limits, closed, plans = output_limits(document), sales_closed(document), plan_of_models(document)
    said = dict(known, **({} if limits is None else {'max_output_tokens': {**(output_limits(known) or {}), **limits}}),
                **({} if closed is None else {'sales_closed': closed, 'offers_full': closed and offers_full(document)}),
                **({'plan_of_models': plans} if plans else {}))
    if isinstance(document, dict) and isinstance(document.get('support_available'), bool):
        said['support_available'] = document['support_available']
    if not account and isinstance(document, dict):  # the public document: what it no longer names goes
        said.pop('legal', None)
        if _legal_pages(document):
            said['legal'] = _legal_pages(document)
    if account and isinstance(document, dict):
        said['account'] = dict({name: document[name] for name in KEPT if name in document},
                               ref=account, read_at=int(time.time()))
    if said != known:
        QgsSettings().setValue(_origin_key('cloud_service', origin), json.dumps(said))


def _account_kept(values: AgentSettings) -> dict:
    """What the service last said of the account in use; {} for another one, signed out, or before the first reading."""
    kept = _announced(values.target).get('account')
    return kept if values.has_key and isinstance(kept, dict) and kept.get('ref') == values.authcfg else {}


def account_units(values: AgentSettings) -> Tuple[Optional[Balance], Optional[int]]:
    """The units of the account in use at the last reading, and when it was made; (None, None) when they are not known.
    Nothing is asked: neither of the service, nor of the user (the master password)."""
    kept = _account_kept(values)
    left, read_at = balance_kept(kept, time.time()), kept.get('read_at')
    return (left, read_at if isinstance(read_at, int) else None) if left is not None else (None, None)


def models_offered(values: AgentSettings, suggested: Sequence[str]) -> Tuple[List[str], List[Tuple[str, str]]]:
    """The models to propose for the account in use, and those only another plan gives, as ``(model, plan)``;
    ``suggested`` while the service said nothing of this account."""
    plans = _announced(values.target).get('plan_of_models')
    return model_choices(account_models(_account_kept(values)), plans if isinstance(plans, dict) else {}, suggested,
                         values.model)


def sales_are_closed(origin: str) -> Optional[bool]:
    """Whether the service last said it has no plan to sell to the account; None when it never said."""
    closed = _announced(origin).get('sales_closed')
    return closed if isinstance(closed, bool) else None


def offers_are_full(origin: str) -> bool:
    """Whether it sells none because no plan has a place left (``sales_are_closed`` is then true as well)."""
    return _announced(origin).get('offers_full') is True


def support_announced(origin: str) -> bool:
    """Whether the service last said it has an address of support."""
    return _announced(origin).get('support_available') is True


def offers_automatic(values: AgentSettings) -> bool:
    """Whether the service said, at the last reading of the account in use, that it can choose the model for it."""
    return _account_kept(values).get('model_by_request') is True


def chooses_model(values: AgentSettings) -> bool:
    """Whether the service is asked to choose the model: « Automatic » was chosen, and it can."""
    return getattr(values, 'model_auto', False) is True and offers_automatic(values)


def model_named(values: AgentSettings) -> str:
    """The model a request names. Left to choose (« Automatic »), the service takes a request only with a model the
    account may name: one saved under another plan would be refused, so the first one of the account goes in its place.
    Chosen by name, it stays: its refusal says which plan gives it."""
    if chooses_model(values):
        named = account_models(_account_kept(values))
        if named and values.model not in named:
            return named[0]
    return values.model


def offers_more_power(values: AgentSettings) -> bool:
    """Whether the user can ask for more power for one request: the service chooses the model, and said it takes it."""
    return chooses_model(values) and _account_kept(values).get('power_more') is True


def account_first_payment(values: AgentSettings) -> str:
    """A first payment at the last reading: "unfinished" (refused, or waiting for the bank: its page is open),
    "processing" (nothing left to do on it), "" otherwise."""
    kept = _account_kept(values)
    if kept.get('subscription_status') == 'incomplete' and kept.get('checkout_pending') is True:
        return 'unfinished'
    return 'processing' if kept.get('checkout_processing') is True else ''


def account_state(values: AgentSettings) -> str:
    """The state of the subscription of the account in use at the last reading; '' when it is not known."""
    state = _account_kept(values).get('subscription_status')
    return state if isinstance(state, str) else ''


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
        expert_python=settings.value(_PREFIX + "expert_python", False, type=bool),
        tool_rules=str(settings.value(_PREFIX + "tool_rules", "{}") or "{}"),
        standing=str(settings.value(_PREFIX + "standing", "[]") or "[]"),
        tool_families=settings.value(_PREFIX + "offer_tools_by_task", True, type=bool),
        haiku_optimized=settings.value(_PREFIX + "haiku_optimized", False, type=bool),
        memory=settings.value(_PREFIX + "memory", True, type=bool),
        keep_request_history=settings.value(_PREFIX + "keep_request_history", True, type=bool),
        model_auto=ours and settings.value(_PREFIX + "model_auto", False, type=bool))


def save_settings(values: AgentSettings) -> None:
    settings = QgsSettings()
    if settings.value(_PREFIX + 'preset', '') == CLOUD_PRESET:
        # The reference an earlier version kept beside the address goes to its own place before it is erased below.
        origin = target_of(str(settings.value(_PREFIX + 'base_url', '') or ''))
        legacy = cloud_ref(origin)
        if legacy:
            set_cloud_ref(origin, legacy)
    elif settings.value(_PREFIX + 'authcfg', ''):
        # A key of the user, for another provider: kept in QGIS until they say to delete it (former_keys.py).
        settings.setValue(_PREFIX + 'former_provider', json.dumps([{
            name: str(settings.value(_PREFIX + name, '') or '') for name in ('preset', 'base_url', 'authcfg')}]))
    settings.setValue(_PREFIX + "preset", CLOUD_PRESET)
    settings.setValue(_PREFIX + "model", values.model)
    settings.setValue(_PREFIX + "model_auto", values.model_auto)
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


def key_store_open() -> bool:
    """QGIS already has its master password: reading or storing a key asks the user nothing."""
    manager = QgsApplication.authManager()
    return manager is not None and not manager.isDisabled() and bool(manager.masterPasswordIsSet())


def key_in_reach(authcfg: str) -> str:
    """The stored key when QGIS already has its master password, "" otherwise: the user is never asked for it."""
    if not key_store_open():
        return ""
    try:
        return read_key(authcfg)
    except KeyStoreError:
        return ""


def own_key_listed(manager, authcfg: str) -> bool:
    """Whether ``authcfg`` has the name and the method of the configurations FilterMate makes. Read without unlocking."""
    listed = manager.availableAuthMethodConfigs().get(authcfg)
    return listed is not None and listed.name() == _AUTH_NAME and listed.method() == _METHOD


def delete_own_key(authcfg: str) -> bool:
    """Delete ``authcfg`` when it is a configuration FilterMate made for a key (its name, its method and the user
    name it sets); True when it went.

    Raises:
        KeyStoreError: The database is locked or unavailable.
    """
    if not authcfg:
        return False
    manager = _auth_manager()
    if not own_key_listed(manager, authcfg):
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
    automatic = chooses_model(values)  # then a level is sent only when the user chose one ("" sends none)
    named = model_named(values)
    longest = (output_limits(_announced(values.target)) or {}).get(named)
    return ProviderConfig(model=named, base_url=values.target, api_key=session.access_token,
                          max_tokens=longest or (haiku_optimization.MAX_OUTPUT_TOKENS if optimized else MAX_TOKENS),
                          effort=effort if automatic or optimized or effort else None, haiku_optimized=optimized,
                          model_by_service=automatic)


def output_limit(values: AgentSettings) -> Optional[int]:
    """The longest answer the service gives with this model, in tokens; None while it does not say."""
    return (output_limits(_announced(values.target)) or {}).get(values.model)


def effort_choices(values: AgentSettings) -> Tuple[str, ...]:
    """The levels of effort offered for this model: those whose reasoning leaves room for an answer."""
    return effort_levels(values.model, output_limit(values))


def _effort_key(values: AgentSettings) -> str:
    # The level chosen under « Automatic » is its own: it is sent whatever model answers.
    model = AUTOMATIC_MODEL if chooses_model(values) else values.model
    return json.dumps([CLOUD_PRESET, values.target, model], separators=(',', ':'))


def _effort_preferences() -> dict:
    try:
        value = json.loads(str(QgsSettings().value(_PREFIX + 'effort_by_model', '{}') or '{}'))
        return value if isinstance(value, dict) else {}
    except (ValueError, RecursionError):
        return {}


def read_effort(values: AgentSettings) -> str:
    """The effort in use for this model and server."""
    saved = _effort_preferences().get(_effort_key(values))
    # Under « Automatic » the low level of the Haiku profile is not sent of itself: it would win over the one of a skill.
    return effective_effort(values.model, saved, haiku_optimized=values.optimized_haiku and not chooses_model(values),
                            limit=output_limit(values))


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
