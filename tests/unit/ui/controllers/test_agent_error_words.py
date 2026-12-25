# -*- coding: utf-8 -*-
"""What the panel says of a failure of the provider, and the button it offers (ui/controllers/agent_error_texts.py).

The module is loaded under a synthetic package (as test_agent_test_provider does); QGIS stays mocked by the root
conftest and the translation is the identity.
"""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_error_words_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return (importlib.import_module(f"{_PKG}.ui.controllers.agent_error_texts"),
            importlib.import_module(f"{_PKG}.core.agent.messages"),
            importlib.import_module(f"{_PKG}.core.agent.providers.base"))


texts, messages, base = _load()
texts.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
words = texts.error_words


def failure(kind, message="", **fields):
    return messages.ProviderError(kind, message, **fields)


def test_a_timeout_of_a_local_model_says_how_long_and_offers_both_ways():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_TIMEOUT, waited=180), ollama=True)
    assert answer.title == "The local model took too long to answer."
    assert "3 min" in answer.advice and "smaller" in answer.advice
    assert (answer.action, answer.settings_too) == (texts.RETRY, True)


def test_a_timeout_of_a_service_does_not_blame_the_model_nor_open_the_settings():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_TIMEOUT, waited=180))
    assert answer.title == "The provider took too long to answer." and "3 min" in answer.advice
    assert (answer.action, answer.settings_too) == (texts.RETRY, False)


def test_a_timeout_without_its_wait_names_the_wait_of_the_plugin():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_TIMEOUT), ollama=True)
    assert "3 min" in answer.advice


def test_a_refused_connection_to_ollama_names_the_address_and_asks_to_start_it():
    answer = words(failure(messages.ERROR_NETWORK, "Connection refused", reason=messages.REASON_REFUSED), ollama=True,
                   address="http://localhost:11434")
    assert answer.title == "Nothing answers at localhost:11434."
    assert "Is Ollama running?" in answer.advice
    assert (answer.action, answer.settings_too) == (texts.RETRY, True)


def test_a_refused_connection_to_a_service_sends_to_the_settings_not_to_a_new_try():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_REFUSED),
                   address="https://api.example.org/v1")
    assert answer.title == "The connection to api.example.org was refused." and answer.action == texts.SETTINGS


@pytest.mark.parametrize("reason", (messages.REASON_HOST, messages.REASON_TLS, messages.REASON_NOT_FOUND,
                                    messages.REASON_REDIRECT))
def test_what_only_the_settings_fix_offers_the_settings(reason):
    kind = messages.ERROR_NETWORK if reason != messages.REASON_NOT_FOUND else messages.ERROR_BAD_REQUEST
    assert words(failure(kind, "x", reason=reason), address="http://x.invalid").action == texts.SETTINGS


def test_a_model_missing_from_ollama_offers_the_download():
    answer = words(failure(messages.ERROR_BAD_REQUEST, "model not found", status=404, reason=messages.REASON_MODEL),
                   ollama=True, model="qwen3:8b")
    assert answer.title == "The model qwen3:8b is not installed in Ollama." and answer.action == texts.DOWNLOAD
    assert not answer.settings_too


def test_a_model_the_service_does_not_know_offers_the_settings():
    answer = words(failure(messages.ERROR_BAD_REQUEST, "x", status=404, reason=messages.REASON_MODEL), model="gpt-x")
    assert answer.title == "The provider does not know the model gpt-x." and answer.action == texts.SETTINGS


def test_a_server_error_is_not_the_users_and_a_new_try_may_work():
    answer = words(failure(messages.ERROR_SERVER, "overloaded", status=529))
    assert answer.title == "The provider has a problem on its side (error 529)."
    assert "Nothing is wrong on your side" in answer.advice and answer.action == texts.RETRY


def test_a_server_error_of_ollama_quotes_what_it_says_and_offers_a_smaller_model():
    answer = words(failure(messages.ERROR_SERVER, "model requires more system memory (10 GiB) than is available",
                           status=500), ollama=True)
    assert "model requires more system memory" in answer.advice and "smaller model" in answer.advice
    assert (answer.action, answer.settings_too) == (texts.RETRY, True)


def test_a_provider_that_rejects_tools_points_to_the_server_and_model_settings():
    error = base.error_from_response(500, b'{"error":{"message":"tools param requires --jinja flag"}}')
    assert error.reason == messages.REASON_TOOL_SUPPORT
    answer = words(error, ollama=True)
    assert answer.action == texts.SETTINGS
    assert "rejected the Agent tool request" in answer.title and "support tool calls" in answer.advice


@pytest.mark.parametrize("reason, title", ((messages.REASON_CUT, "The answer was cut before its end."),
                                           (messages.REASON_EMPTY, "The model sent an empty answer."),
                                           (messages.REASON_UNREADABLE, "The answer of the provider could not be read.")))
def test_a_stream_that_failed_says_what_became_of_the_answer(reason, title):
    answer = words(failure(messages.ERROR_STREAM, "x", reason=reason))
    assert answer.title == title and answer.action == texts.RETRY and answer.advice


def test_a_failure_of_the_network_nobody_knows_keeps_what_qt_said_under_the_advice():
    answer = words(failure(messages.ERROR_NETWORK, "Connection closed"))
    assert answer.title == "The provider could not be reached."
    assert answer.advice == "Connection closed\nCheck your connection, then send the request again."


def test_the_old_cases_keep_their_words_and_buttons():
    assert words(failure(messages.ERROR_AUTH, "no")).action == texts.SETTINGS
    assert words(failure(messages.ERROR_QUOTA, "no")).action == texts.SETTINGS
    assert words(failure(messages.ERROR_RATE_LIMIT, "no")).action == texts.RETRY
    assert words(failure(messages.ERROR_BAD_REQUEST, "bad")).title == "The provider reported a problem: bad"


@pytest.mark.parametrize("message, missing", (
    ('model "qwen3:8b" not found, try pulling it first', True),
    ("The model `gpt-x` does not exist or you do not have access to it.", True),
    ("unknown model", True),
    ("models/gemini-x is not found for API version v1beta", True),
    ("The request is too large", False),
    # What a model that is there says when it fails: not a model to download.
    ("error loading model: unknown model architecture: 'qwen3'", False),
    ("Invalid API key for this model", False),
    ("invalid input: model context exceeded", False),
    ("unknown parameter 'think' for model", False),
    ("No such file or directory: model.bin", False),
    ("invalid model name", False),
    ("", False)))
def test_a_server_that_says_the_model_is_missing(message, missing):
    assert base.names_missing_model(message) is missing


def test_model_field_alone_means_a_missing_model_only_after_a_404():
    assert base.names_missing_model("model: claude-nope") is False
    assert base.names_missing_model("model: claude-nope", answered_404=True) is True
    assert base.error_from_response(404, b'{"type":"error","error":{"type":"not_found_error","message":"model: x"}}'
                                    ).reason == messages.REASON_MODEL


def test_an_address_with_a_password_never_reaches_the_card():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_REFUSED), ollama=True,
                   address="http://user:s3cret@ollama.lan:11434/path")
    assert answer.title == "Nothing answers at ollama.lan:11434." and "s3cret" not in answer.title
    unknown = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_HOST), address="user:pw@@@[bad")
    assert "pw" not in unknown.title


def test_a_server_error_without_a_status_does_not_show_a_made_up_one():
    # The stream of Anthropic says overloaded_error: 529, as its HTTP answer does.
    base_module = importlib.import_module(f"{_PKG}.core.agent.providers.anthropic_messages")
    parser = base_module.AnthropicProvider(base.ProviderConfig("anthropic", "m", api_key="k")).new_parser()
    events = parser.feed(b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error","message":"x"}}\n\n')
    assert events[0].error.status == 529
    assert words(events[0].error).title == "The provider has a problem on its side (error 529)."


def test_a_404_names_the_model_or_only_the_address():
    model = base.error_from_response(404, b'{"error":"model \\"x\\" not found, try pulling it first"}')
    other = base.error_from_response(404, b'{"error":"page not found"}')
    assert (model.reason, other.reason) == (messages.REASON_MODEL, messages.REASON_NOT_FOUND)
    assert base.error_from_response(500, b"{}").reason == ""


# --- the transport: how long a request waits, and what the failures of Qt become --------------------------------

def _transport_module():
    """adapters/agent/qt_transport.py with QGIS and Qt faked: a manager whose timeout is read and set, the settings."""
    for name, path in (("", _ROOT), (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent")):
        package = types.ModuleType("fm_transport_test" + name)
        package.__path__ = [str(path)]
        sys.modules["fm_transport_test" + name] = package
    from unittest.mock import MagicMock
    stubs = {name: MagicMock() for name in ("qgis.PyQt.QtNetwork",) if name not in sys.modules}
    sys.modules.update(stubs)
    try:
        sys.modules["fm_transport_test.core"] = importlib.import_module(f"{_PKG}.core")
        sys.modules["fm_transport_test.core.agent"] = importlib.import_module(f"{_PKG}.core.agent")
        sys.modules["fm_transport_test.core.agent.messages"] = messages
        sys.modules["fm_transport_test.core.agent.providers"] = importlib.import_module(f"{_PKG}.core.agent.providers")
        sys.modules["fm_transport_test.core.agent.providers.base"] = base
        return importlib.import_module("fm_transport_test.adapters.agent.qt_transport")
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


class FakeManager:
    value = 60000
    writes = []

    @classmethod
    def timeout(cls):
        return cls.value

    @classmethod
    def setTimeout(cls, ms):
        cls.writes.append(ms)
        cls.value = ms
        FakeSettings.keys.add("network/network-timeout")


class FakeSettings:
    keys = set()

    def contains(self, key):
        return key in self.keys

    def remove(self, key):
        self.keys.discard(key)


@pytest.fixture
def transport(monkeypatch):
    module = _transport_module()
    FakeManager.value, FakeManager.writes, FakeSettings.keys = 60000, [], set()
    monkeypatch.setattr(module, "QgsNetworkAccessManager", FakeManager)
    monkeypatch.setattr(module, "QgsSettings", FakeSettings)
    return module


def test_a_request_waits_for_the_timer_of_the_plugin_and_the_timeout_of_qgis_is_put_back(transport):
    with transport._patience(180_000) as in_force:
        assert in_force == 180_000 and FakeManager.timeout() == 180_000
    assert FakeManager.timeout() == 60000 and FakeManager.writes == [180_000, 60000]


def test_the_option_that_was_not_in_the_profile_is_not_left_there(transport):
    with transport._patience(180_000):
        pass
    assert "network/network-timeout" not in FakeSettings.keys


def test_the_option_the_user_wrote_stays(transport):
    FakeSettings.keys = {"network/network-timeout"}
    with transport._patience(180_000):
        pass
    assert "network/network-timeout" in FakeSettings.keys


def test_a_failure_while_the_request_is_made_still_puts_the_timeout_back(transport):
    with pytest.raises(RuntimeError):
        with transport._patience(180_000):
            raise RuntimeError("post failed")
    assert FakeManager.timeout() == 60000 and "network/network-timeout" not in FakeSettings.keys


@pytest.mark.parametrize("user", (0, 600_000, 180_000))
def test_a_timeout_the_user_set_higher_or_none_is_not_touched(transport, user):
    FakeManager.value = user
    with transport._patience(180_000) as in_force:
        assert in_force == user
    assert FakeManager.writes == []


def test_the_failures_of_qt_that_say_more_get_their_reason(transport):
    errors = types.SimpleNamespace(ConnectionRefusedError=1, HostNotFoundError=2, SslHandshakeFailedError=3,
                                   TimeoutError=4, ProxyNotFoundError=5, OperationCanceledError=6)
    transport.QNetworkReply = types.SimpleNamespace(NetworkError=errors)
    assert [transport.network_reason(code) for code in (1, 2, 3)] == [
        messages.REASON_REFUSED, messages.REASON_HOST, messages.REASON_TLS]
    # A timeout to connect, a proxy, an abort: "could not be reached" with the text of Qt, not "3 min of silence".
    assert [transport.network_reason(code) for code in (4, 5, 6, 99)] == ["", "", "", ""]


def test_a_cloud_session_to_open_again_is_said_in_the_words_of_the_account():
    said = "Your Cloud session expired. Sign in again."
    answer = words(failure(messages.ERROR_AUTH, said, reason=messages.REASON_SESSION), cloud=True)
    assert (answer.title, answer.advice, answer.action) == (said, "", texts.SETTINGS)


def test_an_identity_service_that_did_not_answer_offers_to_send_again():
    said = "The identity service did not answer."
    answer = words(failure(messages.ERROR_NETWORK, said, reason=messages.REASON_IDENTITY), cloud=True)
    assert (answer.title, answer.action) == (said, texts.RETRY)


def test_a_refusal_of_the_cloud_service_names_its_code_not_its_json():
    error = base.error_from_response(409, b'{"error": {"code": "request_already_submitted"}}')
    assert error.message == "request_already_submitted"
    assert "{" not in words(error, cloud=True).title


@pytest.mark.parametrize("status, body", ((422, b'{"error": {"code": "agent_text_unknown"}}'),
                                          (422, b'{"error": {"code": "agent_instructions_required"}}'),
                                          (410, b'{"error": {"code": "plugin_update_required"}}'),
                                          (404, b'{"detail": "Not Found"}')))
def test_a_cloud_service_that_does_not_match_this_version_asks_for_an_update_not_a_new_try(status, body):
    answer = words(base.error_from_response(status, body), cloud=True)
    assert answer.title == "FilterMate Cloud and this version of FilterMate do not match."
    assert "Update FilterMate" in answer.advice and answer.action == texts.SETTINGS


def test_another_provider_that_answers_not_found_still_points_at_its_address():
    answer = words(base.error_from_response(404, b'{"detail": "Not Found"}'))
    assert "not found" in answer.title and "address" in answer.advice


def test_a_sentence_of_the_provider_wins_over_a_bare_code():
    body = b'{"error": {"code": "x"}, "message": "A sentence for a person."}'
    assert base.error_from_response(400, body).message == "A sentence for a person."


@pytest.mark.parametrize("status, code, title, action", (
    (403, "subscription_required", "FilterMate Cloud needs a subscription or a trial for the agent.", texts.SETTINGS),
    (402, "trial_exhausted", "The trial credit of this account is used up.", texts.SETTINGS),
    (503, "trial_paused", "The trials of FilterMate Cloud are paused until next month; your credit is kept.",
     texts.SETTINGS),
    (402, "quota_exhausted", "The units of this period of your subscription are used up.", texts.SETTINGS),
    (402, "renewal_pending", "The payment of this period of your subscription is not confirmed yet.", texts.RETRY),
    (403, "model_not_in_plan", "The model chosen is not in your plan.", texts.SETTINGS),
    (503, "service_budget_exhausted", "FilterMate Cloud has reached its limit for this month.", texts.RETRY),
    (403, "account_suspended", "This FilterMate Cloud account is suspended.", texts.SETTINGS)))
def test_a_refusal_of_the_cloud_for_the_account_or_the_month_says_which(status, code, title, action):
    """The body FilterMate Cloud sends (app.py: ``{"error": {"code": ...}}``, no sentence): before, a refusal for the
    plan read « check your session », and the monthly limit of the service « a problem on its side, send again »."""
    answer = words(base.error_from_response(status, ('{"error": {"code": "%s"}}' % code).encode()), cloud=True)
    assert (answer.title, answer.action) == (title, action)
    assert "{" not in answer.title and code not in answer.title


def test_units_that_wait_for_the_payment_of_a_renewal_are_not_said_used_up():
    answer = words(base.error_from_response(402, b'{"error": {"code": "renewal_pending"}}'), cloud=True)
    assert "opens with the payment" in answer.advice and "next period" not in answer.advice
    assert answer.settings_too  # the account is there, and says what is open


def test_a_refusal_of_the_cloud_is_known_by_its_code_even_with_a_sentence_beside_it():
    error = base.error_from_response(402, b'{"error": {"code": "quota_exhausted", "message": "Quota reached"}}')
    assert (error.message, error.code) == ("Quota reached", "quota_exhausted")
    assert words(error, cloud=True).title == "The units of this period of your subscription are used up."
    mismatch = base.error_from_response(410, b'{"error": {"code": "plugin_update_required", "message": "Too old"}}')
    assert words(mismatch, cloud=True).title == "FilterMate Cloud and this version of FilterMate do not match."


def test_a_code_of_another_provider_keeps_the_words_of_its_kind():
    """OpenAI answers ``insufficient_quota`` and Anthropic ``overloaded_error``: not codes of FilterMate Cloud."""
    error = base.error_from_response(429, b'{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}')
    assert error.code == "insufficient_quota"
    assert words(error).title == "The credit or quota of this account is used up."
    assert words(base.error_from_response(403, b'{"error": {"code": "quota_exhausted"}}')).title.startswith(
        "The provider refused the API key")


@pytest.mark.parametrize("body", (b"", b"not json", b"[1, 2]", b'{"error": "a sentence"}', b'{"error": {"code": 7}}'))
def test_a_body_without_a_code_gives_none(body):
    assert base.error_from_response(400, body).code == ""
