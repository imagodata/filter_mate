# -*- coding: utf-8 -*-
"""What the panel says of a failure of FilterMate Cloud, and the button it offers (ui/controllers/agent_error_texts.py).

The module is loaded under a synthetic package; QGIS stays mocked by the root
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


def test_a_timeout_says_how_long_and_does_not_open_the_settings():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_TIMEOUT, waited=180))
    assert answer.title == "FilterMate Cloud took too long to answer." and "3 min" in answer.advice
    assert (answer.action, answer.settings_too) == (texts.RETRY, False)


def test_a_timeout_without_its_wait_names_the_wait_of_the_plugin():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_TIMEOUT))
    assert "15 min" in answer.advice


def test_a_refused_connection_to_a_service_sends_to_the_settings_not_to_a_new_try():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_REFUSED),
                   address="https://api.example.org/v1")
    assert answer.title == "The connection to api.example.org was refused." and answer.action == texts.SETTINGS


@pytest.mark.parametrize("reason", (messages.REASON_HOST, messages.REASON_TLS, messages.REASON_NOT_FOUND,
                                    messages.REASON_REDIRECT))
def test_what_only_the_settings_fix_offers_the_settings(reason):
    kind = messages.ERROR_NETWORK if reason != messages.REASON_NOT_FOUND else messages.ERROR_BAD_REQUEST
    assert words(failure(kind, "x", reason=reason), address="http://x.invalid").action == texts.SETTINGS


def test_a_model_the_service_does_not_know_offers_the_settings():
    answer = words(failure(messages.ERROR_BAD_REQUEST, "x", status=404, reason=messages.REASON_MODEL), model="claude-x")
    assert answer.title == "FilterMate Cloud does not know the model claude-x." and answer.action == texts.SETTINGS


def test_a_server_error_is_not_the_users_and_a_new_try_may_work():
    answer = words(failure(messages.ERROR_SERVER, "overloaded", status=529))
    assert answer.title == "FilterMate Cloud has a problem on its side (error 529)."
    assert "Nothing is wrong on your side" in answer.advice and answer.action == texts.RETRY


@pytest.mark.parametrize("reason, title", ((messages.REASON_CUT,
                                            "The answer was cut before its end. What was already received stays "
                                            "counted."),
                                           (messages.REASON_UNREADABLE,
                                            "The answer of FilterMate Cloud could not be read.")))
def test_a_stream_that_failed_says_what_became_of_the_answer(reason, title):
    answer = words(failure(messages.ERROR_STREAM, "x", reason=reason))
    assert answer.title == title and answer.action == texts.RETRY and answer.advice


def test_a_failure_of_the_network_nobody_knows_keeps_what_qt_said_under_the_advice():
    answer = words(failure(messages.ERROR_NETWORK, "Connection closed"))
    assert answer.title == "FilterMate Cloud could not be reached."
    assert answer.advice == "Connection closed\nCheck your connection, then send the request again."


def test_the_old_cases_keep_their_words_and_buttons():
    assert words(failure(messages.ERROR_AUTH, "no")).action == texts.SETTINGS
    assert words(failure(messages.ERROR_QUOTA, "no")).action == texts.SETTINGS
    assert words(failure(messages.ERROR_RATE_LIMIT, "no")).action == texts.RETRY
    assert words(failure(messages.ERROR_BAD_REQUEST, "bad")).title == "FilterMate Cloud reported a problem: bad"


@pytest.mark.parametrize("message, missing", (
    ('model "claude-x" not found', True),
    ("The model `claude-x` does not exist or you do not have access to it.", True),
    ("unknown model", True),
    ("models/claude-x is not found for API version v1beta", True),
    ("The request is too large", False),
    # What a model that is there says when it fails.
    ("Invalid API key for this model", False),
    ("invalid input: model context exceeded", False),
    ("unknown parameter 'think' for model", False),
    ("No such file or directory: model.bin", False),
    ("invalid model name", False),
    ("", False)))
def test_a_server_that_says_the_model_is_missing(message, missing):
    assert base.names_missing_model(message) is missing


def test_the_model_field_alone_means_a_missing_model_after_a_404():
    assert base.names_missing_model("model: claude-nope") is True
    assert base.error_from_response(400, b'{"error":{"message":"model: claude-nope"}}').reason == ""
    assert base.error_from_response(404, b'{"type":"error","error":{"type":"not_found_error","message":"model: x"}}'
                                    ).reason == messages.REASON_MODEL


def test_an_address_with_a_password_never_reaches_the_card():
    answer = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_REFUSED),
                   address="https://user:s3cret@cloud.lan:8443/path")
    assert answer.title == "The connection to cloud.lan:8443 was refused." and "s3cret" not in answer.title
    unknown = words(failure(messages.ERROR_NETWORK, "x", reason=messages.REASON_HOST), address="user:pw@@@[bad")
    assert "pw" not in unknown.title


def test_a_server_error_without_a_status_does_not_show_a_made_up_one():
    # The stream of Anthropic says overloaded_error: 529, as its HTTP answer does.
    base_module = importlib.import_module(f"{_PKG}.core.agent.providers.anthropic_messages")
    parser = base_module.AnthropicProvider(base.ProviderConfig("m", api_key="k")).new_parser()
    events = parser.feed(b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error","message":"x"}}\n\n')
    assert events[0].error.status == 529
    assert words(events[0].error).title == "FilterMate Cloud has a problem on its side (error 529)."


def test_a_404_names_the_model_or_only_the_address():
    model = base.error_from_response(404, b'{"error":"model \\"x\\" not found"}')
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


def test_the_silence_of_the_longest_answer_is_waited_for(transport):
    """FilterMate Cloud gives an answer 900 s at most (STREAM_SECONDS of the service), and a long parameter of a tool comes
    in one piece at its end."""
    assert transport.IDLE_TIMEOUT_MS > 900_000 and texts.DEFAULT_WAIT_SECONDS * 1000 == transport.IDLE_TIMEOUT_MS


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
    answer = words(failure(messages.ERROR_AUTH, said, reason=messages.REASON_SESSION))
    assert (answer.title, answer.advice, answer.action) == (said, "", texts.SETTINGS)


def test_an_identity_service_that_did_not_answer_offers_to_send_again():
    said = "The identity service did not answer."
    answer = words(failure(messages.ERROR_NETWORK, said, reason=messages.REASON_IDENTITY))
    assert (answer.title, answer.action) == (said, texts.RETRY)


def test_a_refusal_of_the_cloud_service_names_its_code_not_its_json():
    error = base.error_from_response(409, b'{"error": {"code": "request_already_submitted"}}')
    assert error.message == "request_already_submitted"
    answer = words(error)
    assert "{" not in answer.title and error.code not in answer.title
    # The first send had arrived: its answer is lost, and it was counted.
    assert "The answer was lost" in answer.title and "counted" in answer.title
    assert "a new request" in answer.advice and answer.action == texts.RETRY


def test_a_version_the_service_no_longer_takes_is_to_update():
    answer = words(base.error_from_response(410, b'{"error": {"code": "plugin_update_required"}}'))
    assert answer.title == "FilterMate Cloud and this version of FilterMate do not match."
    assert answer.advice == "Update FilterMate in the plugin manager of QGIS, then send the request again."
    assert answer.action == texts.SETTINGS


@pytest.mark.parametrize("status, body, action", ((422, b'{"error": {"code": "agent_text_unknown"}}', texts.NEW),
                                                  (422, b'{"error": {"code": "agent_instructions_required"}}', texts.NOTHING),
                                                  (404, b'{"detail": "Not Found"}', texts.SETTINGS)))
def test_a_service_that_may_be_behind_does_not_send_a_version_up_to_date_to_the_manager(status, body, action):
    """« Update FilterMate in the plugin manager » was said to who had just done it, with nothing else to do (audit of
    27/12/2026). The settings hold nothing to put right but the address, which a 404 may come from."""
    answer = words(base.error_from_response(status, body))
    assert answer.title == "FilterMate Cloud and this version of FilterMate do not match."
    advice = ("Install the update of FilterMate if the plugin manager of QGIS offers one. Otherwise the service may not be "
              "ready for this version yet: try again later.")
    if action == texts.NEW:  # a skill this conversation read, for one: it goes with each of its requests
        advice += " A new conversation may go through meanwhile."
    assert (answer.advice, answer.action) == (advice, action)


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
    # It comes back next month: « Send it again » would meet the same refusal.
    (503, "service_budget_exhausted", "FilterMate Cloud has reached its limit for this month.", texts.NOTHING),
    (503, "inference_not_configured", "The agent of FilterMate Cloud is out of service for now.", texts.NOTHING),
    (429, "account_busy", "Another request of this account is still running.", texts.RETRY),
    (413, "request_body_too_large", "This request is too large for FilterMate Cloud.", texts.RETRY),
    (413, "agent_request_too_large", "This request is too large for FilterMate Cloud.", texts.RETRY),
    (403, "account_suspended", "This FilterMate Cloud account is suspended or being closed.", texts.SETTINGS),
    (403, "request_no_longer_authorized", "FilterMate Cloud gave this request up before the model answered.",
     texts.SETTINGS)))
def test_a_refusal_of_the_cloud_for_the_account_or_the_month_says_which(status, code, title, action):
    """The body FilterMate Cloud sends (app.py: ``{"error": {"code": ...}}``, no sentence): before, a refusal for the
    plan read « check your session », and the monthly limit of the service « a problem on its side, send again »."""
    answer = words(base.error_from_response(status, ('{"error": {"code": "%s"}}' % code).encode()))
    assert (answer.title, answer.action) == (title, action)
    assert "{" not in answer.title and code not in answer.title


@pytest.mark.parametrize("error, tab", (
    (dict(kind="auth", message="Your Cloud session expired. Sign in again.", reason="session"), "cloud"),
    (dict(kind="auth", message="no"), "cloud"),
    (dict(kind="quota", message="no"), "cloud"),
    (dict(kind="bad_request", message="x", code="subscription_required"), "cloud"),
    (dict(kind="bad_request", message="x", code="trial_exhausted"), "cloud"),
    (dict(kind="bad_request", message="x", code="trial_paused"), "cloud"),
    (dict(kind="bad_request", message="x", code="quota_exhausted"), "cloud"),
    (dict(kind="bad_request", message="x", code="renewal_pending"), "cloud"),
    (dict(kind="bad_request", message="x", code="account_suspended"), "cloud"),
    (dict(kind="auth", message="x", code="request_no_longer_authorized"), "cloud"),
    (dict(kind="bad_request", message="x", code="model_not_in_plan"), "provider"),
    (dict(kind="bad_request", message="x", reason="model"), "provider"),
    (dict(kind="auth", message="unsupported_model", status=403), "provider"),  # what the service answers, never a 404
    (dict(kind="network", message="x", reason="host"), "provider"),  # the address is beside the model
    (dict(kind="network", message="x", reason="tls"), "provider")))
def test_the_settings_open_on_the_tab_where_it_is_put_right(error, tab):
    """« Open the settings » opened the model for a session that ended, whose words name the account (26/12/2026)."""
    answer = words(messages.ProviderError(**error))
    assert answer.tab == tab and (answer.action == texts.SETTINGS or answer.settings_too)


def test_a_request_too_large_for_the_web_server_before_the_service_is_said_too():
    answer = words(base.error_from_response(413, b""))
    assert answer.title == "This request is too large for FilterMate Cloud." and "fewer images" in answer.advice


# Every other code of the route of the agent (filtermate_cloud/agent_texts.py, relay.py and app.py of the service):
# a fault of the plugin or of the conversation, which the user meets without having caused it.
UNREADABLE = ("invalid_agent_request", "invalid_content", "invalid_message", "invalid_messages", "invalid_output_limit",
              "invalid_tools", "only_client_tools_supported", "only_five_minute_cache_supported",
              "only_inline_documents_supported", "request_too_nested", "streaming_required", "unsupported_content_block",
              "unsupported_output_configuration", "unsupported_request_fields", "invalid_json_value")


@pytest.mark.parametrize("code", UNREADABLE)
def test_a_request_the_service_cannot_read_says_what_to_do_and_names_the_code_for_the_support(code):
    answer = words(base.error_from_response(422, ('{"error": {"code": "%s"}}' % code).encode()))
    assert answer.title == "FilterMate Cloud could not read this request ({}).".format(code)
    assert "start a new conversation" in answer.advice and answer.action == texts.RETRY


def test_a_request_the_model_refuses_is_said_of_the_model_and_forgotten():
    """27/12/2026: the service answered an outage (502) when the provider of the model refused the request itself, too
    long for the model or with an image it cannot read. The plugin tried again twice, then kept the request in the
    conversation, where every later one carried it. The service now answers 422 or 413 with a code of its own."""
    refused = base.error_from_response(422, b'{"error": {"code": "inference_refused"}}')
    answer = words(refused)
    assert answer.title == "The model did not take this request." and answer.action == texts.RETRY
    assert "new conversation" in answer.advice and "inference_refused" not in answer.title + answer.advice
    assert refused.about_content  # forgotten: sent again with the next request, it would be refused again
    too_long = base.error_from_response(413, b'{"error": {"code": "inference_refused"}}')
    assert words(too_long).title == "This request is too large for FilterMate Cloud."
    assert not too_long.about_content  # made shorter instead (AgentSession.shorten)


@pytest.mark.parametrize("detail", ("Sign in to FilterMate", "Session expired or invalid"))
def test_a_session_the_service_refuses_is_to_open_again(detail):
    """A 401 read « Check your FilterMate session, subscription and selected model »: it is the session, and nothing
    else."""
    answer = words(base.error_from_response(401, ('{"detail": "%s"}' % detail).encode()))
    assert (answer.title, answer.action, answer.tab) == ("Your Cloud session expired. Sign in again.", texts.SETTINGS,
                                                         texts.ACCOUNT_TAB)


@pytest.mark.parametrize("status, code", ((403, "subscription_required"), (402, "trial_exhausted"), (503, "trial_paused")))
def test_no_plan_is_advised_while_none_is_sold(status, code):
    error = base.error_from_response(status, ('{"error": {"code": "%s"}}' % code).encode())
    assert "Choose a plan" in words(error, sales_closed=False).advice
    closed = words(error, sales_closed=True)
    assert closed.title == words(error).title and "Choose a plan" not in closed.advice
    if code == "trial_paused":  # the credit comes back next month: there is nothing to do meanwhile
        assert (closed.advice, closed.action) == ("", texts.NOTHING)
    else:
        assert "closed for now" in closed.advice and (closed.action, closed.tab) == (texts.SETTINGS, texts.ACCOUNT_TAB)


@pytest.mark.parametrize("code", ("subscription_required", "trial_exhausted"))
def test_offers_that_are_full_are_not_said_closed(code):
    answer = words(_refused(code), sales_closed=True, offers_full=True)
    assert answer.advice == ("The offers are full for now. The Cloud account tab of the agent settings will offer them "
                             "again once there is a place left.")
    # A subscription, or sales nobody read: full or not, no plan is spoken of
    assert "full" not in words(_refused(code), sales_closed=True, offers_full=True, subscription="active").advice
    assert "full" not in words(_refused(code), sales_closed=None, offers_full=True).advice


PAGE = b"<html><head><title>405</title></head><body><h1>Not Allowed</h1><hr>proxy.lan</body></html>"


@pytest.mark.parametrize("status", (400, 405, 414, 418))
def test_the_page_of_a_proxy_is_never_the_title_of_an_error(status):
    """Up to 300 characters of HTML were shown there (review of 28/12/2026)."""
    answer = words(base.error_from_response(status, PAGE))
    assert f"HTTP {status}" in answer.title and "<" not in answer.title + answer.advice


def test_a_body_nested_without_end_is_an_answer_like_another():
    error = base.error_from_response(400, b'{"error":' + b"[" * 200_000)
    assert error.code == "" and words(error).title == "FilterMate Cloud could not read this request (HTTP 400)."


@pytest.mark.parametrize("consent, model, said", (
    (False, "", "Agree to send your data to FilterMate Cloud to use the agent."),
    (False, "m", "Agree to send your data to FilterMate Cloud to use the agent."),
    (True, "", "Choose a model in the agent settings to use the agent."), (True, "m", "")))
def test_what_the_agent_lacks_is_the_consent_then_a_model(consent, model, said):
    assert texts.missing_words(types.SimpleNamespace(has_consent=consent, model=model)) == said


@pytest.mark.parametrize("fields, said", (
    (dict(kind="rate_limit", message="rate_limit", status=429), "Many steps in one minute: the agent goes on in 42 s…"),
    (dict(kind="rate_limit", message="account_busy", status=429),
     "Another request of this account is still running: trying again in 42 s…"),
    (dict(kind="rate_limit", message="service_busy", status=429), "FilterMate Cloud is busy, trying again in 42 s…"),
    (dict(kind="server", message="Identity service unavailable", status=503),
     "FilterMate Cloud is busy, trying again in 42 s…"),
    (dict(kind="network", message="reset"), "FilterMate Cloud could not be reached, trying again in 42 s…")))
def test_the_wait_before_a_new_try_says_why_and_how_long(fields, said):
    assert texts.retry_words(messages.ProviderError(**fields), 42) == said


def test_units_that_wait_for_the_payment_of_a_renewal_are_not_said_used_up():
    answer = words(base.error_from_response(402, b'{"error": {"code": "renewal_pending"}}'))
    assert "opens with the payment" in answer.advice and "next period" not in answer.advice
    assert answer.settings_too  # the account is there, and says what is open


def test_a_refusal_of_the_cloud_is_known_by_its_code_even_with_a_sentence_beside_it():
    error = base.error_from_response(402, b'{"error": {"code": "quota_exhausted", "message": "Quota reached"}}')
    assert (error.message, error.code) == ("Quota reached", "quota_exhausted")
    assert words(error).title == "The units of this period of your subscription are used up."
    mismatch = base.error_from_response(410, b'{"error": {"code": "plugin_update_required", "message": "Too old"}}')
    assert words(mismatch).title == "FilterMate Cloud and this version of FilterMate do not match."


def test_a_code_the_plugin_does_not_know_keeps_the_words_of_its_kind():
    """``insufficient_quota`` is not a code of FilterMate Cloud: the HTTP answer says the kind."""
    error = base.error_from_response(429, b'{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}')
    assert error.code == "insufficient_quota"
    assert words(error).title == "The credit or quota of this account is used up."
    assert words(base.error_from_response(403, b'{"error": {"code": "another_code"}}')).title == (
        "Check your FilterMate session, subscription and selected model in the agent settings.")


@pytest.mark.parametrize("body", (b"", b"not json", b"[1, 2]", b'{"error": "a sentence"}', b'{"error": {"code": 7}}'))
def test_a_body_without_a_code_gives_none(body):
    assert base.error_from_response(400, body).code == ""


def _refused(code):
    return base.error_from_response(403, ('{"error": {"code": "%s"}}' % code).encode())


@pytest.mark.parametrize("state", ["past_due", "unpaid", "incomplete", "paused"])
@pytest.mark.parametrize("sales_closed", [True, False, None])
def test_a_subscription_held_by_its_payment_is_sent_to_the_billing_portal(state, sales_closed):
    answer = words(_refused("subscription_required"), sales_closed=sales_closed, subscription=state)
    assert answer.title == "The payment of your FilterMate Cloud subscription needs your attention."
    assert "billing portal" in answer.advice and "plan" not in answer.advice
    assert (answer.action, answer.tab) == (texts.SETTINGS, texts.ACCOUNT_TAB)


@pytest.mark.parametrize("code", ["subscription_required", "trial_exhausted", "trial_paused"])
def test_no_plan_is_advised_before_the_sales_are_known(code):
    """A first refusal, before any reading of the account: « Choose a plan » may send to plans that are not sold."""
    answer = words(_refused(code))
    assert answer.advice == "The Cloud account tab of the agent settings shows your account and what it offers."
    assert (answer.action, answer.tab) == (texts.SETTINGS, texts.ACCOUNT_TAB)


@pytest.mark.parametrize("state, advised", [("", True), ("none", True), ("canceled", True), ("active", False),
                                            ("a_state_of_later", False)])
def test_a_plan_is_advised_to_an_account_that_has_none(state, advised):
    """A reading older than the refusal that says a subscription in good standing is no ground to sell a plan."""
    assert ("Choose a plan" in words(_refused("subscription_required"), sales_closed=False,
                                     subscription=state).advice) is advised


# --- what the service says since 28/12/2026 --------------------------------------------------------------------------

@pytest.mark.parametrize("first_payment, said", [
    ("unfinished", "The first payment of your subscription is not finished. Go on with it or give it up in your account "
                   "on the FilterMate Cloud site."),
    ("processing", "Payment is being confirmed. Refresh your account after Checkout.")])
def test_a_first_payment_reads_as_on_the_account_page(first_payment, said):
    """It sent to the billing portal, which has nothing of a first payment to take up again."""
    error = failure(messages.ERROR_AUTH, "x", status=403, code="subscription_required")
    answer = words(error, subscription="incomplete", first_payment=first_payment)
    if first_payment == "processing":  # nothing to do on the payment: no attention asked for it
        assert (answer.title, answer.advice) == (said, "")
    else:
        assert answer.advice == said
    assert (answer.action, answer.tab) == (texts.SETTINGS, texts.ACCOUNT_TAB)
    assert "billing portal" in words(error, subscription="past_due").advice


@pytest.mark.parametrize("wait, said", [
    (None, "in a moment."), (30, "in a moment."), (90, "in a moment."), (91, "in 2 min."), (149, "in 3 min."),
    (3569, "in 60 min."), (3600, "in 60 min."), (float("nan"), "in a moment."),
    (float("inf"), "in a moment.")])
def test_requests_counted_by_the_hour_say_how_long_to_wait(wait, said):
    answer = words(failure(messages.ERROR_RATE_LIMIT, "x", status=429, code="rate_limit", retry_after=wait))
    assert answer.title.format().endswith(said) and answer.action == texts.RETRY
