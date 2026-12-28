"""Real QGIS OAuth/PKCE, account storage and Cloud UI against simulated services."""
import base64
import http.server
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import types
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
profile = tempfile.mkdtemp(prefix='filtermate-cloud-qgis-')
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = profile
os.environ['QGIS_AUTH_DB_DIR_PATH'] = profile
os.environ['FILTERMATE_LOG_DIR'] = profile

from qgis.core import Qgis, QgsApplication  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QLocale, QTimer, QTranslator  # noqa: E402


def token(**claims):
    """An access or refresh token as the identity service makes them, read for its account and its dates."""
    return 'head.' + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b'=').decode() + '.sign'


ACCESS = token(sub='tester', sid='one', exp=int(time.time()) + 300)
PAGE = 'Vous êtes connecté à FilterMate Cloud'


def check_library(origin, parent, values, target_of):
    from unittest.mock import patch
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtWidgets import QDialog, QLabel, QTreeWidget
    from filter_mate.adapters.agent.recipes_store import read_recipes, write_recipes
    from filter_mate.core.services.favorites_service import FavoritesService
    from filter_mate.ui.dialogs.cloud_library import CloudLibraryDialog
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    project = QgsProject.instance()
    layer = QgsVectorLayer('Point?field=height:integer', 'Buildings', 'memory')
    assert layer.isValid()
    project.addMapLayer(layer)
    service = FavoritesService()
    service.set_database(str(Path(profile) / 'favorites.db'), 'test-project')
    expression = '"height" > 15'
    assert service.add_favorite('Buildings above 15 m', expression, layer_name=layer.name(),
                                layer_id=layer.id(), spatial_config={'source_layer_signature': 'private/path'})
    write_recipes([{'id': 'r1', 'name': 'Tall buildings', 'request': 'Private request text', 'live': True,
                   'steps': [{'tool': 'apply_filter', 'arguments': {'layer_name': layer.id(), 'expression': expression}}]}])
    drafts, rows = {}, {}
    changed = []

    def request(path, body=None):
        if path == '/v1/library' and body is None:
            return {'items': list(rows.values()), 'limits': {'favorite': 100, 'recipe': 20}}
        if path == '/v1/library' and body is not None:
            key = ('1' if body['kind'] == 'favorite' else '2') * 32
            drafts[key] = body
            rows[key] = {'id': key, 'name': body['name'], 'kind': body['kind'], 'revision': key, 'version': 1}
            return rows[key]
        if path == '/v1/library/delete':
            del rows[body['id']]
            return {'deleted': True}
        key = path.split('/')[4]
        if path.endswith('/1'):
            return {**rows[key], 'content': drafts[key]['content']}
        return {**rows[key], 'versions': [{'version': 1}]}

    settings = AgentSettingsDialog(values, target_of, parent, cloud_library=(service, lambda: changed.append(True)))
    assert not settings.cloud_account.library_button.isHidden()
    assert settings.cloud_account.library_button.text() == 'Bibliothèque Cloud…'

    def check_usage(dialog):
        summary = dialog.findChild(QLabel).text()
        assert '90 %' in summary and '0,50 réservées' in summary, summary
        table = dialog.findChild(QTreeWidget)
        assert table.topLevelItemCount() == 1
        assert table.topLevelItem(0).text(3) == 'Estimé'
    usage = {'limit_micro_usd': 2_000_000, 'spent_micro_usd': 1_800_000, 'reserved_micro_usd': 5_000,
             'remaining_micro_usd': 195_000, 'period_ends_at': 1_800_000_000, 'calls': [
                 {'model': 'claude-haiku-5-5', 'state': 'settled', 'charged_amount': 50_000,
                  'usage_confirmed': False, 'created_at': 1_799_900_000}]}
    with patch.object(settings.cloud_account, '_account_request', return_value=usage), patch.object(QDialog, 'exec', check_usage):
        settings.cloud_account._usage()

    dialog = CloudLibraryDialog(request, lambda: origin, service, lambda: changed.append(True), settings)
    dialog.refresh()
    module = CloudLibraryDialog.__module__
    with patch(module + '._confirm', return_value=True), patch(module + '.QInputDialog.getItem',
             side_effect=lambda *args, **kwargs: (args[3][0], True)):
        dialog.favorite_button.click()
        dialog.recipe_button.click()
        assert dialog.items.count() == 2, dialog.status.text()
        favorite, recipe = drafts['1' * 32], drafts['2' * 32]
        assert favorite['content'] == {'layer_name': 'Buildings', 'expression': expression, 'description': '', 'tags': []}
        assert recipe['content']['steps'][0]['arguments']['layer_name'] == 'Buildings'
        assert 'Private request' not in json.dumps(recipe) and layer.id() not in json.dumps(recipe)
        dialog.items.setCurrentRow(0)
        dialog.copy_button.click()
        assert service.get_favorite_by_name('Buildings above 15 m (2)').expression == expression, dialog.status.text()
        assert not layer.subsetString()
        dialog.items.setCurrentRow(1)
        dialog.copy_button.click()
        copies = read_recipes()
        assert copies[1]['name'] == 'Tall buildings (2)' and 'live' not in copies[1], dialog.status.text()
        assert changed == [True]
        dialog.delete_button.click()
        assert dialog.items.count() == 1
        assert service.count == 2 and len(read_recipes()) == 2
    dialog.reject()
    settings.close()
    service.teardown()
    print('PASS personal library sends, imports and deletes versions without running layer actions')


def check_words(language, translated, origin, values, target_of):
    """What an account reads of itself in ``language``: its trial, on the page and in the window of the usage, its plan by
    its name, the models it has. What it reads is then what the agent shows before any request."""
    from dataclasses import replace
    from unittest.mock import patch
    from qgis.PyQt.QtWidgets import QDialog, QLabel, QTreeWidget
    from filter_mate.adapters.agent.settings import account_units, cloud_ref
    from filter_mate.ui.widgets.agent_panel import AgentPanel, AgentSettingsDialog

    def tr(text, context='AgentPanel'):
        found = QCoreApplication.translate(context, text)
        assert (found != text) == translated, (language, text, found)
        return found

    QLocale.setDefault(QLocale(language))
    written, shots = QLocale().toString, os.environ.get('FM_SHOTS')
    haiku, sonnet = 'claude-haiku-5-5', 'claude-sonnet-5-6'
    plans = [{'code': 'essential', 'name': 'Essentiel', 'monthly_eur_cents_ex_tax': 900, 'models': [haiku]},
             {'code': 'pro', 'name': 'Pro', 'monthly_eur_cents_ex_tax': 2900,
              'models': [haiku, sonnet, 'claude-sonnet-5-5']}]
    trial = {'email': 'tester@example.test', 'subscription_status': 'none', 'plan': None, 'checkout_available': False,
             'limit_micro_usd': 0, 'spent_micro_usd': 0, 'reserved_micro_usd': 0, 'remaining_micro_usd': 0,
             'period_ends_at': None, 'trial_limit_micro_usd': 250_000, 'trial_remaining_micro_usd': 243_000,
             'trial_paused': False, 'models': [haiku], 'plans': plans, 'calls': [
                 {'model': haiku, 'state': 'settled', 'charged_amount': 7_000, 'usage_confirmed': True,
                  'created_at': 1_799_900_000}]}
    values = replace(values, authcfg=cloud_ref(origin), model='claude-sonnet-5-5')
    dialog, panel, seen = AgentSettingsDialog(values, target_of), AgentPanel(), []
    dialog.select_tab('cloud')
    dialog.resize(560, 720)
    account = dialog.cloud_account

    def look(window):
        seen.append(window.findChild(QLabel).text())
        seen.append(window.findChild(QTreeWidget).topLevelItem(0).text(2))
        window.show()
        if shots:
            window.grab().save(f'{shots}/usage_{language}.png')

    left = tr('Trial: {} units left of {}.').format(written(24.3, 'f', 1), '25')
    for says, after in (({}, tr('Once they are used, the agent stops until new subscriptions open.')),
                        ({'checkout_available': True}, tr('Once they are used, the agent stops until you choose a plan.')),
                        ({'trial_paused': True}, tr(
                            'The trials of FilterMate Cloud are paused until next month; your credit is kept.', 'AgentChat'))):
        with patch.object(account, '_account_request', return_value=dict(trial, **says)), \
                patch.object(QDialog, 'exec', look):
            assert account.refresh() is True, account.note.text()
            del seen[:]
            account._usage()
        assert account.note.text().splitlines()[1:] == [left, after], account.note.text()
        assert seen == [left + '\n' + after, written(0.7, 'f', 4)], seen
    dialog.show()
    QgsApplication.processEvents()
    if shots:
        dialog.grab().save(f'{shots}/account_{language}.png')
    assert [dialog.model.itemText(row) for row in range(dialog.model.count())] == [haiku, 'claude-sonnet-5-5']
    assert dialog.chosen_model() == 'claude-sonnet-5-5'  # saved with a version of before: it stays

    units, read_at = account_units(values)
    panel.set_units(units, read_at=read_at)
    said = panel.units_gauge.accessibleDescription()
    assert not panel.units_gauge.isHidden() and tr('{} left of {}').format(written(24.3, 'f', 1), '25') in said, said
    assert tr('Last reading: {}').split('{}')[0] in said, said

    essential = dict(trial, subscription_status='active', plan='essential', remaining_units=412.5,
                     limit_micro_usd=5_000_000, remaining_micro_usd=4_125_000, period_ends_at=int(time.time()) + 90_000)
    with patch.object(account, '_account_request', return_value=essential):
        assert account.refresh() is True, account.note.text()
    assert account.note.text().splitlines()[1] == tr('Subscription: {} · {} units remaining').format('Essentiel', '412')
    dialog.close()
    panel.deleteLater()
    print('PASS the account says its trial, its plan and its models in ' + language)


def check_after(language, translated, origin, values, target_of):
    """What an account reads when its payment is awaited or the agent is out of service, its prices, and a refusal of a
    request; and the test of the transcription, which asks the service before it records."""
    from dataclasses import replace
    from unittest.mock import patch
    from filter_mate.adapters.agent import speech_settings
    from filter_mate.adapters.agent.settings import cloud_ref
    from filter_mate.core.agent.messages import ProviderError
    from filter_mate.core.agent.speech import SpeechSettings
    from filter_mate.ui.controllers.agent_error_texts import error_words
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog
    from filter_mate.ui.widgets.agent_speech import SpeechSettingsDialog

    def tr(text, context='AgentPanel'):
        found = QCoreApplication.translate(context, text)
        assert (found != text) == translated, (language, text, found)
        return found

    QLocale.setDefault(QLocale(language))
    shots = os.environ.get('FM_SHOTS')
    dialog = AgentSettingsDialog(replace(values, authcfg=cloud_ref(origin)), target_of)
    dialog.select_tab('cloud')
    dialog.resize(560, 720)
    account = dialog.cloud_account

    def said(name, status):
        with patch.object(account, '_account_request', return_value=status):
            assert account.refresh() is True, account.note.text()
        dialog.show()
        QgsApplication.processEvents()
        if shots:
            dialog.grab().save(f'{shots}/{name}_{language}.png')
        return account.note.text()

    plans = [{'code': 'essential', 'name': 'Essentiel', 'monthly_eur_cents_ex_tax': 900, 'models': []}]
    awaited = said('unpaid', {'subscription_status': 'active', 'plan': None, 'checkout_available': False})
    assert awaited == tr('The payment of this period of your subscription is not confirmed yet.', 'AgentChat') + '\n' + tr(
        'Its units open with the payment, usually within an hour. Refresh your account then.'), awaited
    out = said('out_of_service', {
        'subscription_status': 'none', 'plan': None, 'checkout_available': True, 'plans': plans, 'trial_units': 0,
        'trial_paused': False, 'trial_limit_micro_usd': 250_000, 'trial_remaining_micro_usd': 243_000})
    assert tr('The agent of FilterMate Cloud is out of service for now.', 'AgentChat') in out, out
    price = QLocale().toString(9.0, 'f', 2)
    assert account.essential_button.text() == tr('{} · €{}/month excl. tax').format('Essentiel', price), \
        account.essential_button.text()

    def words(text):
        return QCoreApplication.translate('AgentPanel', text)

    offers = {'subscription_status': 'none', 'plan': None, 'trial_units': 0}
    pro = {'code': 'pro', 'name': 'Pro', 'monthly_eur_cents_ex_tax': 2900, 'models': [], 'full': True}
    said('one_offer_full', dict(offers, checkout_available=True, plans=[dict(plans[0], full=False), pro]))
    assert account.essential_button.isEnabled() and account.pro_button.isVisible() and not account.pro_button.isEnabled()
    assert account.pro_button.text() == words('{} · full for now').format('Pro'), account.pro_button.text()
    full = said('offers_full', dict(offers, checkout_available=False, plans=[dict(plans[0], full=True), pro]))
    assert words('The offers are full for now. Try again later.') in full, full
    assert words('New subscriptions are currently closed.') not in full and not account.pro_button.isVisible(), full
    assert not account.site_button.isVisible()
    unfinished = said('first_payment_not_finished', dict(offers, subscription_status='incomplete', checkout_pending=True,
                                                         checkout_available=True, plans=[dict(plans[0], full=False), pro]))
    assert unfinished == words('The first payment of your subscription is not finished. Go on with it or give it up in your '
                               'account on the FilterMate Cloud site.') and account.site_button.isVisible(), unfinished
    dialog.close()

    refused = ProviderError('bad_request', 'x', code='subscription_required')
    unread = error_words(refused)
    assert unread.advice == tr('The Cloud account tab of the agent settings shows your account and what it offers.',
                               'AgentChat'), unread.advice
    due = error_words(refused, sales_closed=False, subscription='past_due')
    assert (due.title, due.advice) == (
        tr('The payment of your FilterMate Cloud subscription needs your attention.', 'AgentChat'),
        tr('Check your payment in the billing portal, from the Cloud account tab of the agent settings.', 'AgentChat'))

    recorded = []
    with patch.object(speech_settings, 'cloud_takes_dictation', return_value=False):
        speech = SpeechSettingsDialog(SpeechSettings(service='cloud'), saver=lambda _values: None, signed_in=lambda: True,
                                      capture_factory=lambda *args: recorded.append(args))
        speech.consent.setChecked(True)
        speech.show()
        speech.test_microphone.click()
        QgsApplication.processEvents()
        assert not recorded and speech.test_status.text() == tr(
            'FilterMate Cloud does not transcribe dictation yet. Use the dictation of your system or Whisper on this '
            'computer (Microphone settings).', 'AgentSpeech'), speech.test_status.text()
        if shots:
            speech.grab().save(f'{shots}/speech_{language}.png')
        speech.done(0)
    print('PASS the account awaits a payment, is out of service, prices its offers and refuses in ' + language)


def main():
    app = QgsApplication([], True)
    app.initQgis()
    assert app.authManager().setMasterPassword('temporary-test-profile-only', True)
    package = types.ModuleType('filter_mate')
    package.__path__ = [str(Path(__file__).resolve().parents[2])]
    sys.modules['filter_mate'] = package
    from filter_mate.adapters.agent.cloud_account import CloudLogin, refreshed_secret
    from filter_mate.adapters.agent.settings import (
        AgentSettings, cloud_ref, key_in_reach, provider_config, read_key, set_cloud_ref, store_key, target_of,
    )
    from filter_mate.core.agent.cloud_session import Session
    from filter_mate.core.agent.providers import create_provider
    from filter_mate.ui.widgets.agent_panel import AgentSettingsDialog

    translation = QTranslator()
    assert translation.load(str(Path(__file__).resolve().parents[2] / 'i18n' / 'FilterMate_fr.qm'))
    app.installTranslator(translation)
    QLocale.setDefault(QLocale('fr_FR'))  # as QGIS does with its language
    captured = []

    class Identity(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == '/v1/me':
                assert self.headers['Authorization'] == 'Bearer ' + ACCESS
                self.answer({'email': 'tester@example.test', 'subscription_status': 'none', 'checkout_available': False})
                return
            issuer = origin + '/auth/realms/filtermate'
            value = {'api_url': origin, 'issuer': issuer, 'client_id': 'filtermate-plugin',
                'authorization_endpoint': issuer + '/protocol/openid-connect/auth',
                'token_endpoint': issuer + '/protocol/openid-connect/token'}
            self.answer(value)

        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())
            captured.append(form)
            if self.path.endswith('/logout'):
                self.send_response(204)
                self.end_headers()
                return
            self.answer({'access_token': ACCESS, 'refresh_token': 'rotated-test-refresh',
                         'expires_in': 300, 'token_type': 'Bearer'})

        def answer(self, value):
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Identity)
    origin = 'http://127.0.0.1:' + str(server.server_port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    loop = QEventLoop()
    result, failures, cancelled, pages = [], [], [], []
    outcome = {'code': 'local-test-code'}

    def browser(url, prompt='create'):
        params = parse_qs(urlsplit(url.toString()).query)
        assert params['code_challenge_method'] == ['S256']
        assert params['prompt'] == [prompt]
        callback = params['redirect_uri'][0] + '/?' + urlencode(dict(outcome, state=params['state'][0]))

        def finish():
            try:
                with urlopen(callback, timeout=5) as response:
                    assert response.status == 200
                    pages.append(response.read().decode('utf-8'))
            except Exception:
                failures.append('Loopback callback failed')
        threading.Thread(target=finish, daemon=True).start()
        return True

    login = CloudLogin(browser=browser)
    login.completed.connect(lambda secret: (result.append(secret), loop.quit()))
    login.failed.connect(lambda reason: (failures.append(reason), loop.quit()))
    login.cancelled.connect(lambda: (cancelled.append(True), loop.quit()))
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(8000)

    def page_read(count):
        while len(pages) < count and not failures and timer.isActive():
            QgsApplication.processEvents()
        return pages[-1]

    try:
        login.start(origin, 'create')
        loop.exec()
        assert result and not failures, failures
        assert 'Vous n’êtes pas connecté à FilterMate Cloud' in page_read(1)  # nobody said it was kept
        session = Session.load(result[0], origin)
        assert len(captured[0]['code_verifier'][0]) >= 43
        assert captured[0]['code'] == ['local-test-code']
        outcome = {'error': 'access_denied'}
        timer.start(8000)
        login.start(origin, 'create')
        loop.exec()
        assert cancelled and not failures and not login.active and not login.server.isListening()
        assert 'Connexion annulée' in page_read(2) and PAGE not in pages[-1]
        assert len(result) == len(captured) == 1
        authcfg = store_key(result[0])
        set_cloud_ref(origin, authcfg)
        assert read_key(authcfg) == result[0]
        values = AgentSettings(model='claude-haiku-5-5', base_url=origin, authcfg=authcfg, key_target=target_of(origin),
                               haiku_optimized=True)
        request = create_provider(provider_config(values, result[0])).build_request('Specialized prompt', [], [])
        assert request.headers['Authorization'] == 'Bearer ' + ACCESS
        assert 'x-api-key' not in request.headers
        expired = Session(session.origin, session.issuer, session.token_endpoint, session.client_id,
                          session.access_token, session.refresh_token, 1)
        store_key(expired.serialize(), authcfg)
        rotated = refreshed_secret(values, expired.serialize())
        assert read_key(authcfg) == rotated and not Session.load(rotated, origin).expired()
        assert captured[-1]['grant_type'] == ['refresh_token']
        dialog = AgentSettingsDialog(values, target_of)
        dialog.select_tab('cloud')
        assert not dialog.cloud_account.isHidden()
        assert dialog.haiku_optimized.isEnabled()
        assert dialog.cloud_account.connect_button.text() == 'Changer de compte'
        dialog.cloud_account.refresh()
        assert 'tester@example.test' in dialog.cloud_account.note.text()
        dialog.cloud_account._remove()
        assert not cloud_ref(origin) and captured[-1]['refresh_token'] == ['rotated-test-refresh']
        dialog.cloud_account.login.origin = origin
        dialog.cloud_account._connected(result[0])
        assert cloud_ref(origin) and cloud_ref(origin) != authcfg
        current_account = cloud_ref(origin)

        # The same account again, by the browser: the same reference in the authentication database, the page says so
        outcome = {'code': 'local-test-code'}
        failures.clear()
        dialog.cloud_account.login.browser = lambda url: browser(url, 'login')
        kept, count = read_key(current_account), len(pages)
        store_key(json.dumps(dict(json.loads(kept), refresh_token='former-refresh')), current_account)
        timer.start(8000)
        dialog.cloud_account.connect_button.click()
        assert PAGE in page_read(count + 1), pages[-1]
        assert cloud_ref(origin) == current_account and 'former-refresh' not in read_key(current_account)
        (Path(profile) / 'page.html').write_text(pages[-1], encoding='utf-8')
        # A session past its own dates is one to open again, before anything is asked
        over = json.loads(kept)
        now = int(time.time())
        over.update(access_token=token(sub='tester', exp=now - 7000), refresh_token=token(exp=now - 5000),
                    expires_at=now - 7000)
        store_key(json.dumps(over), current_account)
        assert key_in_reach(current_account) == json.dumps(over)
        dialog.cloud_account.destination_changed()
        dialog.cloud_account._actions()
        assert dialog.cloud_account.connect_button.text() == 'Se reconnecter', dialog.cloud_account.connect_button.text()
        store_key(kept, current_account)
        dialog.cloud_account._expired = False
        dialog.cloud_account._actions()
        assert dialog.cloud_account.connect_button.text() == 'Changer de compte'

        def leave_browser_open(url):
            loop.quit()
            return True

        dialog.cloud_account.login.browser = leave_browser_open
        timer.start(8000)
        dialog.cloud_account.connect_button.click()
        loop.exec()
        assert dialog.cloud_account.login.active and not dialog.cloud_account.cancel_button.isHidden()
        assert dialog.cloud_account.login.server.isListening()
        assert dialog.cloud_account.cancel_button.text() == 'Annuler'
        dialog.cloud_account.cancel_button.click()
        assert not dialog.cloud_account.login.active and dialog.cloud_account.cancel_button.isHidden()
        assert dialog.cloud_account.connect_button.isEnabled() and cloud_ref(origin) == current_account
        dialog.close()
        print('PASS browser PKCE, callback, cancellation, AuthManager storage, refresh and Cloud controls')
        check_library(origin, None, values, target_of)
        check_words('fr_FR', True, origin, values, target_of)
        check_after('fr_FR', True, origin, values, target_of)
        app.removeTranslator(translation)
        check_words('en_US', False, origin, values, target_of)
        check_after('en_US', False, origin, values, target_of)
        print('PASS QGIS ' + Qgis.QGIS_VERSION)
    finally:
        login.cancel()
        server.shutdown()
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
