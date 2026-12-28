# -*- coding: utf-8 -*-
"""Personal cloud login with system browser and PKCE; no extra plugin dependency."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from urllib.parse import urlencode, urlsplit

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QLocale, QObject, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtNetwork import QHostAddress, QNetworkAccessManager, QNetworkRequest, QTcpServer
from qgis.PyQt.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QPushButton, QVBoxLayout, QWidget

from ...core.agent import sign_in_page
from ...core.agent.cloud_session import (
    DEFAULT_URL, PAYMENT_DUE, SIGN_IN_SECONDS, SUBSCRIBED, Discovery, Login, Session, SignInRefused, opens_no_agent,
    service_url, trial_units,
)
from ...core.agent.cloud_usage import MICRO_USD_PER_UNIT, balance, offers_full
from .bounded_http import HttpFailure, _qgis_proxy_factory, fetch, fetch_later, on_abort, owned_by
from .settings import (
    KeyStoreError, cloud_ref, delete_own_key, key_in_reach, key_store_open, read_key, remember_service, set_cloud_ref,
    store_key, support_announced, legal_links)

logger = logging.getLogger("FilterMate.agent")
MAX_CALLERS = 16  # the connections to the local callback whose request is waited for at once
CALLER_SECONDS = 10  # how long each has to send it: a browser sends it whole, at once
HELD_MS = 500  # how often a sign-in held back asks whether it can end
RENEWED_ELSEWHERE_MS = 1000  # what another QGIS of the profile has to keep the session it renewed at the same time
SUSPENDED = ('account_suspended', 'account_closing')  # the refusals the support answers for
ON_THE_SITE = SUSPENDED + ('another_checkout_is_pending',)  # those whose way out is in the account on the site


def _tr(text):
    return QCoreApplication.translate('AgentPanel', text)


class CloudAccountError(ValueError):
    cloud_public = True
    code = ''  # the refusal of the service, when it is one


class ReconnectRequired(CloudAccountError):
    sign_in_again = True  # read by the provider (core cannot import this module): the session is over


class _Unreachable(ValueError):
    """The service did not answer: the connection is to check, not the account."""


class _Stopped(_Unreachable):
    """Stop ended the wait: nothing failed."""
    stopped = True  # read by the chat, which says it without an error


def _stored_session(secret, origin):
    """The session kept in QGIS; one that cannot be read (signed out, damaged) is a session to open again."""
    try:
        return Session.load(secret, origin)
    except ValueError:
        raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.')) from None


def _sales_closed_words(status=None):
    """No plan is for sale: what the account opens all the same (account_gate.py) is said with it. ``status``: the profile
    read, whose plans may all be there and have no place left."""
    return '{} {}'.format(_tr('The offers are full for now. Try again later.') if offers_full(status)
                          else _tr('New subscriptions are currently closed.'),
                          _tr('Your account already opens the recipes and the Processing algorithms of FilterMate.'))


class LegalLinks(QWidget):
    """The legal pages the service names, as links: nothing when it names none.

    ``ask``: called by one more link, shown while no page is known, for the screen of the agreement to ask the service
    where they are (nothing is asked without that click). ``show_links`` is then given what came of it: ``none`` (the
    service names no page) or ``failed`` (it was not read)."""

    def __init__(self, parent=None, ask=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        for page, words in (('terms', _tr('Terms')), ('privacy', _tr('Privacy')), ('notice', _tr('Legal notice'))):
            button = self.buttons[page] = QPushButton(words, self)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet('text-decoration: underline;')
            button.clicked.connect(lambda _checked=False, page=page: self._open(page))
            row.addWidget(button)
        self.ask_button = self.note = None
        if ask is not None:
            self.ask_button = QPushButton(_tr('Read the terms of this service'), self)
            self.ask_button.setFlat(True)
            self.ask_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.ask_button.setStyleSheet('text-decoration: underline;')
            self.ask_button.setAutoDefault(False)  # Enter in the address field asks nothing of the service
            self.ask_button.clicked.connect(lambda _checked=False: ask())
            row.addWidget(self.ask_button)
            self.note = QLabel(self)
            self.note.setWordWrap(True)
            self.note.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(self.note, 1)
        row.addStretch()
        self._addresses = {}
        self.setVisible(False)

    def show_links(self, links, asked=''):
        """``asked``: what came of the reading asked for here, when no page is known: ``reading``, ``none``,
        ``failed``."""
        self._addresses = dict(links)
        for page, button in self.buttons.items():
            button.setVisible(page in self._addresses)
            button.setToolTip(self._addresses.get(page, ''))
        if self.ask_button is not None:
            unknown = not self._addresses
            self.ask_button.setVisible(unknown and asked != 'none')
            self.ask_button.setEnabled(asked != 'reading')
            said = {'none': _tr('This service names no legal page.'),
                    'failed': _tr('FilterMate Cloud could not be reached. Check your connection, then try again.')}
            self.note.setText(said.get(asked, '') if unknown else '')
            self.note.setVisible(bool(self.note.text()))
        self.setVisible(bool(self._addresses) or self.ask_button is not None)

    def _open(self, page):
        if page in self._addresses:
            QDesktopServices.openUrl(QUrl(self._addresses[page]))


def _on_the_service(address, origin):
    """Whether ``address`` is a page of the service at ``origin`` itself: https, exactly its host and port, nothing before
    them. Before a first payment it can ask for an agreement on a page of its own, which then leads to Stripe."""
    if not address.isascii() or any(char <= ' ' or char == '\\' for char in address):  # read otherwise by a browser
        return False
    url, service = urlsplit(address), urlsplit(service_url(origin))
    if url.scheme != 'https' or service.scheme != 'https' or not QUrl(address).isValid():
        return False
    host = service.netloc.lower()
    host = host[:-4] if host.endswith(':443') else host
    allowed = {host, service.netloc.lower()}
    if service.port in (None, 443):
        allowed.add(host + ':443')
    return url.netloc.lower() in allowed


def _refusal_words(status, code, path=''):
    """What the service refuses for the account, its billing or its library (``path``: the route asked), in words: the same
    for the codes that ask for the same thing. "" for the others."""
    if code == 'library_version_conflict':
        return _tr('This item changed on another device. Refresh the library before updating it.')
    if code in ('library_limit_reached', 'library_plan_required'):
        return _tr('Your current plan has no space for this item.')
    if code == 'library_item_missing':
        return _tr('This item is no longer in your Cloud library. Refresh the library.')
    if code == 'invalid_library_content' or status == 413:
        return _tr('This item exceeds the library limits or uses unsupported content.')
    if status == 422 and not code and path.startswith('/v1/library'):
        # Refused for its form, before the library looks at it: only a name can be
        return _tr('The Cloud library does not take this name. Give the item a shorter one, on one line and without '
                   'invisible characters (some emoji hold some), then send it again.')
    if code == 'sales_not_open':
        return _sales_closed_words()
    if code == 'sales_full':  # this offer only: another may be for sale
        return _tr('This offer has no place left for now. Try again later.')
    if code in SUSPENDED:  # the first is said of an account being closed as well
        return '{} {}\n{}'.format(
            QCoreApplication.translate('AgentChat', 'This FilterMate Cloud account is suspended or being closed.'),
            QCoreApplication.translate('AgentChat', 'If you did not ask to close it, contact support.'),
            _tr('This does not stop a subscription: cancel it in your account on the FilterMate Cloud site.'))
    if code == 'another_checkout_is_pending':
        return _tr('The payment of another offer is still open. Finish it or give it up in your account on the '
                   'FilterMate Cloud site, then try again.')
    if code == 'checkout_payment_pending':
        return _tr('Payment is being confirmed. Refresh your account after Checkout.')
    if code == 'use_billing_portal_for_existing_subscription':
        return _tr('This account already has a subscription. Refresh your account, then open “{}”.').format(
            _tr('Manage billing'))
    if code == 'billing_portal_not_available':
        return _tr('This account has no billing page yet.')
    if code == 'billing_customer_missing':  # erased at Stripe
        return _tr('This account no longer has a billing page: there is nothing to manage there. A new subscription opens '
                   'another one.')
    if code in ('customer_mismatch', 'checkout_changed', 'checkout_expired', 'plan_change_in_progress',
                'plan_change_not_available'):
        return _tr('The billing of this account is changing. Wait a moment, refresh your account, then try again.')
    if status == 429:
        return QCoreApplication.translate('AgentChat', 'Too many requests for now: try again in a moment.')
    return ''


def _json(reply, path=''):
    if reply.status != 200:
        try:
            code = json.loads(reply.content)['error']['code']
        except (ValueError, KeyError, TypeError, RecursionError):
            code = None
        code = code if isinstance(code, str) else ''
        if reply.status == 401:
            raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.'))
        words = _refusal_words(reply.status, code, path)
        if words:
            refusal = CloudAccountError(words)
            refusal.code = code
            raise refusal
        if reply.status >= 500:  # the account has nothing to do with it
            raise CloudAccountError('{} {}'.format(
                QCoreApplication.translate('AgentChat', 'FilterMate Cloud has a problem on its side (error {}).').format(
                    reply.status),
                QCoreApplication.translate('AgentChat', 'Nothing is wrong on your side. Try again later.')))
        raise CloudAccountError(_tr('The service could not complete this request. Check your account and try again.'))
    try:
        value = json.loads(reply.content)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, TypeError, RecursionError):
        raise ValueError(_tr('The service returned an unreadable answer.')) from None


_FORM = {'Content-Type': 'application/x-www-form-urlencoded'}


class _Renewal:
    """A session being renewed, once for all who need it meanwhile: a request, the account page, the library.

    Its answer is read and kept from the event loop, by none of those who wait. A request sent while the account page
    waits runs in an event loop above the one of the page, which goes on only after it: left to the page, the answer
    would be waited for forever.
    """

    under_way = {}  # by reference of the session: the service takes each refresh token once

    def __init__(self, values, secret, session):
        self._values, self._secret, self._session = values, secret, session
        self._loops, self._ended, self._renewed, self._failure = [], False, '', None
        self.under_way[values.authcfg] = self
        try:
            with owned_by(''):  # Stop ends the wait of the chat, never this: cut, the refresh token may be spent for nothing
                fetch_later(self._answered, session.token_endpoint, body=urlencode({
                    'grant_type': 'refresh_token', 'client_id': session.client_id, 'refresh_token': session.refresh_token
                }).encode(), headers=_FORM, max_bytes=100_000, timeout_ms=15000)
        except Exception:  # it did not leave: no answer will come, and the next ones would wait for it forever
            self.under_way.pop(values.authcfg, None)
            raise

    def _answered(self, outcome, waited=False):
        if getattr(outcome, 'status', 0) in (400, 401) and not waited:
            # Another QGIS of the profile may have renewed it at the same time, and not kept its session yet
            QTimer.singleShot(RENEWED_ELSEWHERE_MS, lambda: self._answered(outcome, True))
            return
        try:
            self._renewed = self._keep(outcome)
        except Exception as exc:  # whatever it is, each who waits raises it: none may be left waiting
            self._failure = exc
        self.under_way.pop(self._values.authcfg, None)
        self._ended = True
        for loop in self._loops:
            loop.quit()

    def _keep(self, outcome):
        values, session = self._values, self._session
        if cloud_ref(values.target) != values.authcfg:
            raise ReconnectRequired(_tr('Your Cloud session changed. Sign in again.'))
        kept = read_key(values.authcfg)
        if kept != self._secret:  # signed in again to the same account, or renewed by another QGIS: the one to use
            return kept
        if isinstance(outcome, HttpFailure):
            raise _Unreachable(_tr('The identity service did not answer.'))
        if outcome.status in (400, 401):
            raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.'))
        renewed = Session.from_tokens(session.discovery(), _json(outcome), previous_refresh=session.refresh_token)
        serialized = renewed.serialize()
        store_key(serialized, values.authcfg)
        return serialized

    def wait(self):
        """The secret kept, once renewed; raises what the renewal ended with."""
        if not self._ended:
            loop = QEventLoop()
            self._loops.append(loop)
            forget = on_abort(loop.quit)
            try:
                loop.exec()
            finally:
                forget()
                self._loops.remove(loop)
        if not self._ended:
            raise _Stopped(QCoreApplication.translate('AgentChat', 'Stopped.'))
        if self._failure is not None:
            raise self._failure
        return self._renewed


def refreshed_secret(values, secret, refused=''):
    """Refresh before a paid turn and persist rotated credentials in QgsAuthManager; a renewal under way is waited for.

    ``refused``: the access token the service has just refused, though its dates are good (a clock that is wrong, a key of
    the service changed). It is renewed as one that expired, unless another has taken its place in QGIS since: another
    QGIS of this profile, or the account page, renewed it first."""
    session = _stored_session(secret, values.target)
    renewal = _Renewal.under_way.get(values.authcfg)  # begun for a token that ended, or was refused: whoever asks has it
    if renewal is None:
        if not session.expired() and session.access_token != refused:
            return secret
        renewal = _Renewal(values, secret, session)
    return renewal.wait()


def _logout(session):
    return {'url': session.issuer + '/protocol/openid-connect/logout', 'body': urlencode({
        'client_id': session.client_id, 'refresh_token': session.refresh_token
    }).encode(), 'headers': _FORM, 'max_bytes': 100_000, 'timeout_ms': 5000}


def _logout_later(session):
    """A sign-out nobody waits for: without a network the session ends by itself at the service."""
    with owned_by(''):
        fetch_later(lambda outcome: logger.debug("Agent: the former session was closed (%s)",
                                                 getattr(outcome, 'status', outcome)), **_logout(session))


def _close_unkept(session):
    """A session opened and not kept in QGIS is closed at the service, where it would stay open for weeks. Not when the
    one kept is the same for the service, or may be (one of them does not say, or it is out of reach: the master
    password is not asked for this): closing it would sign QGIS out."""
    ref = cloud_ref(session.origin)
    if ref:
        try:
            if not session.apart_from(Session.load(key_in_reach(ref), session.origin)):
                return
        except ValueError:
            return
    _logout_later(session)


def access_token_source(values):
    """Refresh each model step, including long tool loops and reused conversations; ``refused``: see ``refreshed_secret``."""
    def current(refused=''):
        if cloud_ref(values.target) != values.authcfg:
            raise ReconnectRequired(_tr('Your Cloud session changed. Sign in again.'))
        try:
            secret = refreshed_secret(values, read_key(values.authcfg), refused)
        except KeyStoreError as exc:  # the master password of QGIS refused: asked again with the next request
            raise CloudAccountError(str(exc)) from exc
        return _stored_session(secret, values.target).access_token
    return current


class CloudLogin(QObject):
    completed = pyqtSignal(str)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()
    held = pyqtSignal()  # signed in in the browser; ``completed`` comes once ``hold`` no longer holds the session back
    page_opened = pyqtSignal()  # in the browser, or to open by hand (``address``); or that address is over
    described = pyqtSignal()  # the public document of the service is read and kept: its legal pages, to link

    def __init__(self, parent=None, browser=None, hold=None, confirm=None):
        """``confirm(creates)``: asked before the browser opens when an account created now could not use the agent
        (``opens_no_agent``), with whether one is about to be; False gives the sign-in up."""
        super().__init__(parent)
        self.browser = browser or QDesktopServices.openUrl
        self.hold = hold or (lambda session: False)
        self.confirm = confirm or (lambda creates: True)
        self.manager = QNetworkAccessManager(self)
        self.proxy = _qgis_proxy_factory()
        self.manager.setProxyFactory(self.proxy)
        self.server = QTcpServer(self)
        self.server.setMaxPendingConnections(4)
        self.server.newConnection.connect(self._connections)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timed_out)
        self.recheck = QTimer(self)
        self.recheck.setSingleShot(True)
        self.recheck.setInterval(HELD_MS)
        self.recheck.timeout.connect(self._hold_again)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._fail(_tr('The identity service did not answer.')))
        self.reply = None
        self.active = False
        self.flow = None
        self.address = ''  # the page of the sign-in, while it waits to be opened by hand
        self.session = None  # held back: opened, not given yet
        self.unkept = []  # the sessions opened for a sign-in given up meanwhile, to close at the service
        self.buffers = {}
        self.page = None  # the connection of the browser that came back: its page waits for how the sign-in ends
        self.trial_units = 0  # what the public document of the service offers an account created (cloud_session.trial_units)

    def start(self, origin, prompt=''):
        self.cancel()
        self.trial_units = 0  # what an earlier sign-in read is never promised again: the document of this one says it
        try:
            self.origin = service_url(origin or DEFAULT_URL)
        except ValueError as exc:
            self.failed.emit(str(exc))
            return
        self.active = True
        self.prompt = prompt
        self._request(self.origin + '/.well-known/filtermate-agent', self._discovered)

    def open_again(self):
        """The page of the sign-in under way, opened once more in the browser (closed, or lost there): the same sign-in,
        so that a page still open stays good, and the wait starts again. The first to come back ends it. False when
        there is no page to open."""
        if self.flow is None or self.flow.used:
            return False
        if self.prompt == 'create':  # the account may have been created since: its sign-in leads to the form as well
            self.prompt = ''
        self.flow.opened_again()
        self._open_page()
        return True

    def _open_page(self):
        """Without a browser to open (a container, a remote session) the sign-in waits all the same: its page can be
        opened by hand, in a browser of this computer."""
        self.timer.start(SIGN_IN_SECONDS * 1000)
        address = self.flow.authorization_url(self.prompt)
        self.address = '' if self.browser(QUrl(address)) else address
        self.page_opened.emit()

    def cancel(self):
        self._end()
        self.answer_browser(_tr('Sign-in cancelled'))
        self._close_unkept()

    def _end(self):
        """Nothing is listened to nor waited for any more; the browser that came back still waits for its page."""
        self.active = False
        self.flow = None
        self.address = ''
        self.timer.stop()
        self.recheck.stop()
        self.deadline.stop()
        self.server.close()
        if self.session is not None:
            self.unkept.append(self.session)
            self.session = None
        if self.reply is not None:
            self.reply.abort()
            self.reply.deleteLater()
            self.reply = None
        for socket in list(self.buffers):
            socket.abort()

    def _fail(self, text):
        if self.active:
            self._end()
            self.answer_browser(_tr('You are not signed in to FilterMate Cloud'), text)
            self.failed.emit(text)
            self._close_unkept()

    def _timed_out(self):
        self._fail(_tr('Sign-in timed out. If you created your account meanwhile, it may already exist: connect with it.'))

    def _close_unkept(self):
        """Once no sign-in is under way: the session of the next one may be the same for the service."""
        while self.unkept and not self.active:
            _close_unkept(self.unkept.pop())

    def answer_browser(self, title, reason='', mark='stopped'):
        """The page of the browser that came back, if one still waits: said once, when it is known how the sign-in
        ended (``done``: the session is kept in QGIS), or that QGIS is needed to end it (``waiting``)."""
        socket, self.page = self.page, None
        if socket is not None:
            self._show_page(socket, title, reason, mark)

    @staticmethod
    def _show_page(socket, title, reason='', mark='stopped', status='200 OK'):
        socket.write(sign_in_page.answer(
            title, [part for part in (reason, _tr('You can close this page and return to QGIS.')) if part], mark,
            str(QgsApplication.locale()), status))
        socket.flush()  # now: the event loop may be busy with what follows the sign-in
        socket.disconnectFromHost()

    def _request(self, url, callback):
        request = QNetworkRequest(QUrl(url))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = self.manager.get(request)
        self.reply = reply
        received = bytearray()

        def read():
            received.extend(bytes(reply.readAll()))
            if len(received) > 100_000:
                self._fail(_tr('The identity service returned too much data.'))

        def finished():
            if not self.active or self.reply is not reply:
                return
            read()
            if not self.active:
                return
            self.reply = None
            self.deadline.stop()
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            reply.deleteLater()
            if status != 200:
                self._fail(_tr('Sign-in could not be completed. Check your connection and try again.'))
                return
            try:
                callback(json.loads(received))
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):  # AttributeError: not an object
                self._fail(_tr('The identity service returned an invalid answer.'))
        reply.readyRead.connect(read)
        reply.finished.connect(finished)
        self.deadline.start(15000)

    def _discovered(self, value):
        discovery = Discovery.read(value, self.origin)
        self.trial_units = trial_units(value)
        remember_service(self.origin, value)
        self.described.emit()
        if self.prompt != 'login' and opens_no_agent(value):  # said before an account is created, not after
            try:
                goes_on = self.confirm(self.prompt == 'create')
            except RuntimeError:  # the window it was asked over is gone, and the question with it
                goes_on = False
            if not self.active:  # the page of the account closed while it was asked
                return
            if not goes_on:
                self.cancel()
                self.cancelled.emit()
                return
        if not self.server.listen(QHostAddress('127.0.0.1'), 0):
            self._fail(_tr('The local sign-in callback could not start.'))
            return
        self.flow = Login(discovery, self.server.serverPort())
        self._open_page()

    def _connections(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if len(self.buffers) >= MAX_CALLERS:
                socket.abort()
                socket.deleteLater()
                continue
            self.buffers[socket] = bytearray()
            socket.readyRead.connect(lambda socket=socket: self._callback(socket))
            socket.disconnected.connect(lambda socket=socket: self._left(socket))
            QTimer.singleShot(CALLER_SECONDS * 1000, lambda socket=socket: self._cut(socket))

    def _cut(self, socket):
        if socket in self.buffers:  # its request is still not whole
            socket.abort()

    def _left(self, socket):
        self.buffers.pop(socket, None)
        if self.page is socket:  # the page was closed before its answer: the sign-in goes on
            self.page = None
        socket.deleteLater()

    def _callback(self, socket):
        if not self.active or self.flow is None or socket not in self.buffers:
            return
        self.buffers[socket].extend(bytes(socket.readAll()))
        raw = bytes(self.buffers[socket])
        if len(raw) > 16_384:
            socket.abort()
            return
        if b'\r\n\r\n' not in raw:
            return
        try:
            lines = raw.decode('ascii').split('\r\n')
            method, target, version = lines[0].split(' ')
            if method != 'GET' or version not in ('HTTP/1.1', 'HTTP/1.0'):
                raise ValueError()
            headers = dict(line.split(':', 1) for line in lines[1:] if ':' in line)
            host = next((value.strip() for key, value in headers.items() if key.lower() == 'host'), '')
            form = self.flow.token_form(target, host)
        except SignInRefused:
            self.buffers.pop(socket)
            words = _tr('The sign-in was not completed in the browser. Connect again.')
            if self.flow.used:
                self.page = socket
                self._fail(words)
            else:  # this page expired: another one may still end the sign-in, and the wait goes on
                self._show_page(socket, _tr('You are not signed in to FilterMate Cloud'), words)
            return
        except (ValueError, UnicodeError):  # not the return waited for: it changes nothing, and the wait goes on
            self.buffers.pop(socket)
            self._show_page(socket, _tr('QGIS is not waiting for this page'), status='400 Bad Request')
            return
        self.page = socket
        self.buffers.pop(socket)
        self.server.close()
        self.timer.stop()
        if form is None:
            self.cancel()
            self.cancelled.emit()
            return
        self._exchange(self.flow, form)
        if self.address:  # opened by hand: there is nothing to open any more
            self.address = ''
            self.page_opened.emit()

    def _exchange(self, flow, form):
        """The code for a session. « Cancel » does not cut it: the service may have opened the session already, which is
        then to be closed."""
        with owned_by(''):
            fetch_later(lambda outcome: self._exchanged(flow, outcome), flow.discovery.token_endpoint,
                        body=urlencode(form).encode(), headers=_FORM, max_bytes=100_000, timeout_ms=15000)

    def _exchanged(self, flow, outcome):
        session, refused = None, _tr('Sign-in could not be completed. Check your connection and try again.')
        if not isinstance(outcome, HttpFailure) and outcome.status == 200:
            try:
                session = Session.from_tokens(flow.discovery, json.loads(outcome.content))
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):  # AttributeError: not an object
                refused = _tr('The identity service returned an invalid answer.')
        if self.flow is not flow:  # cancelled meanwhile; this object may be gone with its page
            if session is not None:
                self.unkept.append(session)
                self._close_unkept()
        elif session is None:
            self._fail(refused)
        else:
            self.session = session
            if self.hold(session):
                self._free = False
                self.recheck.start()
                self.held.emit()
            else:
                self._give()

    def _hold_again(self):
        """Free twice in a row: what waited behind a request that has just ended (a message queued) goes first."""
        if self.session.over():
            self._timed_out()
            return
        free = not self.hold(self.session)
        if free and self._free:
            self._give()
            return
        self._free = free
        self.recheck.start()

    def _give(self):
        session, self.session = self.session, None  # whoever takes it keeps it, or closes it
        self._end()
        self.completed.emit(session.serialize())
        # Whoever keeps the session has said so to the browser (``answer_browser``); without a word, it was not kept.
        self.answer_browser(_tr('You are not signed in to FilterMate Cloud'))
        self._close_unkept()


class CloudAccountWidget(QWidget):
    """Independent Cloud account actions, with credentials kept in QgsAuthManager."""
    account_changed = pyqtSignal()
    account_read = pyqtSignal()  # what the service said of it is kept (``remember_service``): its units, its models
    sign_in_cancelled = pyqtSignal()  # here, in QGIS; refused in the browser, ``login.cancelled`` says it

    def __init__(self, origin, parent=None, before_change=None, in_use=None):
        """``before_change(origin)``: another account is about to be used there, False when it cannot be;
        ``in_use(origin)``: the agent works under the account kept there, and another one waits for its end."""
        super().__init__(parent)
        from ...ui.widgets.address_row import AddressRow
        self._origin = origin
        self._before_change = before_change
        self._in_use = in_use or (lambda _origin: False)
        self._forget()
        self._read = False
        self._detached = False
        self._put_away = False  # taken back from the settings, which closed
        self._busy = False
        self._library_of = (None, None)
        self._prompt = QTimer(self)
        self._prompt.setSingleShot(True)
        self._prompt.timeout.connect(self._to_finish_in_qgis)
        self.login = CloudLogin(self, hold=self._must_wait, confirm=self._goes_on)
        self.login.page_opened.connect(self._page_opened)
        self.login.described.connect(self._show_legal)
        self.login.held.connect(self._waits)
        self.login.completed.connect(self._connected)
        self.login.failed.connect(self._failed)
        self.login.cancelled.connect(self.cancel_sign_in)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        first = QHBoxLayout()
        self.connect_button = QPushButton(_tr('Connect FilterMate'), self)
        self.register_button = QPushButton(_tr('Create an account'), self)
        self.cancel_button = QPushButton(_tr('Cancel'), self)
        self.refresh_button = QPushButton(_tr('Refresh account'), self)
        self.remove_button = QPushButton(_tr('Sign out'), self)
        first.addWidget(self.connect_button)
        first.addWidget(self.register_button)
        first.addWidget(self.cancel_button)
        first.addWidget(self.refresh_button)
        first.addWidget(self.remove_button)
        layout.addLayout(first)
        self.note = QLabel(_tr('Sign in in your browser. The session is kept in the QGIS authentication database.'), self)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.note)
        self.address = AddressRow(self)
        layout.addWidget(self.address)
        offers = QHBoxLayout()
        self.essential_button = QPushButton(self)
        self.pro_button = QPushButton(self)
        self.checkout_buttons = {'essential': self.essential_button, 'pro': self.pro_button}
        self.manage_button = QPushButton(_tr('Manage billing'), self)
        for button in (self.essential_button, self.pro_button, self.manage_button):
            offers.addWidget(button)
        layout.addLayout(offers)
        self.legal_links = LegalLinks(self)
        self.connect_button.clicked.connect(self.sign_in)
        self.register_button.clicked.connect(lambda: self._connect('create'))
        self.cancel_button.clicked.connect(self.cancel_sign_in)
        self.refresh_button.clicked.connect(self.refresh)
        self.remove_button.clicked.connect(self._remove)
        self.essential_button.clicked.connect(lambda: self._billing('essential'))
        self.pro_button.clicked.connect(lambda: self._billing('pro'))
        self.manage_button.clicked.connect(lambda: self._billing(None))
        account_tools = QHBoxLayout()
        self.usage_button = QPushButton(_tr('View usage…'), self)
        self.profile_button = QPushButton(_tr('Manage my profile'), self)
        self.reference_button = QPushButton(_tr('Copy support reference'), self)
        self.support_button = QPushButton(_tr('Account support…'), self)
        self.site_button = QPushButton(_tr('My account on the site'), self)
        self.library_button = QPushButton(_tr('Cloud library…'), self)
        self.library_button.hide()
        self.library_button.clicked.connect(lambda: self._library(*self._library_of))
        account_tools.addWidget(self.profile_button)
        account_tools.addWidget(self.usage_button)
        account_tools.addWidget(self.library_button)
        account_tools.addWidget(self.reference_button)
        account_tools.addWidget(self.support_button)
        account_tools.addWidget(self.site_button)
        account_tools.addStretch()
        layout.addLayout(account_tools)
        layout.addWidget(self.legal_links)
        self.profile_button.clicked.connect(self._profile)
        self.reference_button.clicked.connect(self._copy_reference)
        self.support_button.clicked.connect(self._support)
        self.site_button.clicked.connect(self._site)
        self.usage_button.clicked.connect(self._usage)
        layout.addStretch()
        self._actions()

    def _forget(self):
        """What the service last said of the account: its profile, that its session is over, why it refused a request."""
        self._status, self._expired, self._refused = {}, False, ''

    def enable_library(self, favorites, recipes_changed):
        self.library_button.show()
        self._library_of = (favorites, recipes_changed)

    def cancel(self):
        waited = self.login.active
        self.login.cancel()
        self._actions()
        if waited:
            self.sign_in_cancelled.emit()

    def cancel_sign_in(self):
        self.cancel()
        self._initial_note()

    def close_account_page(self):
        self._detached = True
        self.cancel()

    # The agent has one account page (ui/controllers/agent_welcome_cloud.py), shown by the settings while they are open:
    # a sign-in goes on whether they are or not.

    def lend(self, origin):
        """The settings show the page: ``origin`` gives the address typed there. The account is read again for them; a
        sign-in under way is shown as it is, with its « Cancel »."""
        self._origin, self._put_away = origin, False
        if not self.login.active:
            self.forget_reading()
            self._actions()
            self._initial_note()

    def take_back(self, origin):
        """The settings close: the page goes out of sight, and is not deleted with them. A sign-in under way goes on,
        unless it is to an address they do not keep (``origin``)."""
        self._origin, self._put_away = origin, True
        self.setParent(None)
        self.destination_changed()

    def destination_changed(self):
        destination = self._origin()
        if destination != getattr(self, '_shown_origin', None):
            self._shown_origin = destination
            self._forget()
            self.cancel()
            self._initial_note()

    def _show_legal(self):
        """The pages the service names, with or without a session: known as soon as a sign-in starts."""
        self.legal_links.show_links(legal_links(self._origin()))

    def _actions(self):
        self._show_legal()
        has_session, over = self.signed_in, self._over()
        renewable = has_session and not self._expired and not self.login.active
        available = renewable and not over
        self.connect_button.setText(_tr('Reconnect') if self.expired else _tr('Change account') if has_session
                                    else _tr('Connect FilterMate'))
        self.connect_button.setEnabled(not self.login.active and not self._busy)
        self.register_button.setVisible(not has_session)
        self.register_button.setEnabled(not self.login.active and not self._busy)
        self.cancel_button.setVisible(self.login.active)
        self.address.set_address(self.login.address)
        # Its dates alone say it is over, and the clock of this computer may have been put right since: the service knows
        self.refresh_button.setEnabled(renewable and not self._busy)
        for button in (self.profile_button, self.usage_button, self.library_button):
            button.setEnabled(available and not self._busy)
        self.remove_button.setEnabled(has_session and not self._busy and not self.login.active)
        self.manage_button.setEnabled(available and self._status.get('portal_available') is True and not self._busy)
        self.reference_button.setVisible(bool(self._status.get('account_reference')))
        self.support_button.setVisible(self._has_support())
        self.site_button.setVisible(self._refused in ON_THE_SITE or self._unfinished(self._status))
        self.reference_button.setEnabled(available and not self._busy)
        offers = {item['code']: item for item in self._status.get('plans', [])}
        for code, button in self.checkout_buttons.items():
            label = offers.get(code)
            visible = bool(label and self._status.get('checkout_available') is True)
            full = visible and label.get('full') is True  # no place left: said in its place, and not offered
            button.setVisible(visible)
            button.setEnabled(available and not self._busy and not full)
            button.setToolTip(_tr('This offer has no place left for now. Try again later.') if full else '')
            if visible:
                try:
                    name = str(label['name'])[:32]
                    button.setText(_tr('{} · full for now').format(name) if full else _tr(
                        '{} · €{}/month excl. tax').format(
                            name, QLocale().toString(int(label['monthly_eur_cents_ex_tax']) / 100, 'f', 2)))
                except (KeyError, ValueError, TypeError, OverflowError):  # OverflowError: a price no float holds
                    button.hide()

    def _over(self):
        """The session kept can no longer be renewed, by its own dates: « Reconnect » is said before anything failed.
        Not known while QGIS has not its master password (never asked for a button), nor of a session unreadable."""
        origin = self._origin()
        try:
            return Session.load(key_in_reach(cloud_ref(origin)), origin).over()
        except ValueError:
            return False

    # What the welcome of AGENT reads of the account (ui/controllers/agent_welcome_cloud.py): it signs in and reads the
    # account through this widget, never shown there, and says its words in the welcome.

    @property
    def signed_in(self):
        """A session is kept for this service; it may have expired (``expired``)."""
        return bool(cloud_ref(self._origin()))

    @property
    def expired(self):
        """The session kept is over, by its own dates or as the service said: sign in again."""
        return self._expired and self.signed_in or self._over()

    @property
    def status(self):
        """The profile the service sent at the last refresh (``GET /v1/me``); empty before, or after a sign-out."""
        return dict(self._status)

    @property
    def read(self):
        """The last reading of the account, by a sign-in or by ``refresh``, was read and said."""
        return self._read

    @property
    def busy(self):
        """A request to the service is under way (its reply is waited for in a nested event loop)."""
        return self._busy

    def forget_reading(self):
        """What the last reading said, forgotten: the welcome reads the account at each click, and the settings may
        have signed in or out since (an ``expired`` or a profile of before would sign in again for nothing). Another
        FilterMate Cloud set up meanwhile is taken as ``destination_changed`` takes it."""
        self.destination_changed()
        if not self.login.active:
            self._forget()
            self._read = False

    def sign_in(self):
        """Connect FilterMate: the sign-in in the browser, the session kept in the QGIS authentication database."""
        self._connect('login' if cloud_ref(self._origin()) else '')

    def _initial_note(self):
        self.note.setText(_tr('Your Cloud session expired. Sign in again.') if self.expired
                          else _tr('Cloud session saved. Refresh your account.') if cloud_ref(self._origin())
                          else _tr('Sign in in your browser. The session is kept in the QGIS authentication database.'))

    def _connect(self, prompt=''):
        self._read = False
        self.note.setText(self._waiting_words(prompt))
        self.login.start(self._origin(), prompt)
        self._actions()

    @staticmethod
    def _waiting_words(prompt):
        words = _tr('Finish signing in in your browser, then return to QGIS.')
        if prompt != 'login':  # an account may be created: the link of its e-mail comes back here from this browser only
            words += '\n' + _tr('Did you confirm your e-mail on another device? Cancel, then connect again.')
        return words

    def _page_opened(self):
        """The browser opened, or there is none: the address of the page is then shown, to open by hand, until it came
        back."""
        self._actions()
        self.note.setText('{} {}\n{}'.format(
            _tr('The browser could not be opened.'),
            _tr('Open this address in a browser of this computer to sign in, then return to QGIS.'),
            _tr('If QGIS runs in a container or on another computer, the sign-in cannot end in your browser.'))
            if self.login.address else self._waiting_words(self.login.prompt))

    @staticmethod
    def _goes_on(creates):
        """Whether to go on to the browser, once it is said that an account created now does not open the agent. Who
        connects may have one already, for whom nothing changes: it is said first, and Yes is the default. No word of
        why nothing is sold: the public document does not say whether the sales are closed or the offers full."""
        from ...ui.widgets.agent_panel import ask_plain
        lines = [] if creates else [_tr('If you already have an account, sign in as usual.')]
        lines += ['{} {}'.format(
            _tr('FilterMate Cloud takes no new subscription for now.'),
            _tr('An account created now opens the recipes and the Processing algorithms of FilterMate, but not the agent.')),
            _tr('Go on to the sign-in page?')]
        return ask_plain(QApplication.activeWindow(), _tr('Create an account') if creates else _tr('Connect FilterMate'),
                         '\n\n'.join(lines), yes=not creates)

    def _must_wait(self, session):
        """Another account waits for the end of what the agent does under the one in use, whose conversation closes with
        it; the same one goes on under the same reference, at once."""
        origin = self.login.origin
        if self._detached or origin != self._origin() or not self._in_use(origin):
            return False
        try:
            return not session.same_account(Session.load(key_in_reach(cloud_ref(origin)), origin))
        except ValueError:
            return True

    def _waits(self):
        words = _tr('The agent is working: the account changes when it is done.')
        self._actions()
        self.note.setText(words)
        self.login.answer_browser(_tr('Return to QGIS to finish signing in'), words, 'waiting')

    def _connected(self, secret):
        origin = self.login.origin
        session = Session.load(secret, origin)
        if self._detached or origin != self._origin():
            # The page closed, or another FilterMate Cloud set up meanwhile: nothing stored, and the note no longer
            # asks to finish signing in.
            _close_unkept(session)
            self._actions()
            self._initial_note()
            return
        old = cloud_ref(origin)
        self._prompt.start(1000)  # only fires when QGIS asks something meanwhile, behind the browser: its master password
        try:
            before = self._kept(old, origin)
            if before is not None and session.same_account(before):
                # The same reference: the conversation of this account and what it was allowed go on.
                set_cloud_ref(origin, store_key(secret, old))
            else:
                if self._before_change and self._before_change(origin) is False:
                    raise CloudAccountError(_tr('The current conversation could not be closed. Try again.'))
                # A new reference separates this account's conversations from all previous sessions.
                set_cloud_ref(origin, store_key(secret))
                self._discard(old, origin)
        except (ValueError, KeyStoreError) as exc:
            self._prompt.stop()
            _close_unkept(session)
            self.login.answer_browser(_tr('You are not signed in to FilterMate Cloud'), str(exc))
            self._failed(str(exc))
            return
        self._prompt.stop()
        self.login.answer_browser(_tr('You are signed in to FilterMate Cloud'), mark='done')
        self._call_user()
        if before is not None and session.apart_from(before):
            _logout_later(before)
        self._forget()
        self.account_changed.emit()
        self._actions()
        self.note.setText(_tr('Cloud session saved. Refresh your account.'))
        self.refresh()

    @staticmethod
    def _kept(ref, origin):
        """The session stored under ``ref``; None when there is none to read. The master password refused is raised, before
        anything of the account in use is put away."""
        try:
            return Session.load(read_key(ref), origin)
        except ValueError:
            return None
        except KeyStoreError:
            if not key_store_open():
                raise
            return None  # this entry alone cannot be read: it keeps nobody from signing in

    def _to_finish_in_qgis(self):
        """The browser would wait for the answer given in QGIS, and hide the question: its page sends back there."""
        self.login.answer_browser(
            _tr('Return to QGIS to finish signing in'),
            _tr('QGIS asks for the master password of its authentication database, where your session is kept.'), 'waiting')
        self._call_user()

    @staticmethod
    def _call_user():
        """The browser is in front: QGIS asks for attention in the task bar. It never takes the front, nor the keyboard
        from what is being typed elsewhere."""
        if QApplication.activeWindow() is None:
            QApplication.alert(None)  # every window of QGIS

    def _failed(self, text):
        self._actions()
        self.note.setText(text)
        if not self._in_use(self._origin()):  # the line under the thread is then the one of the request, and says nothing
            self._call_user()

    def _session(self, refused=''):
        from .settings import AgentSettings
        origin = self._origin()
        ref = cloud_ref(origin)
        values = AgentSettings(base_url=origin, authcfg=ref)
        try:
            return Session.load(refreshed_secret(values, read_key(ref), refused), origin)
        except KeyStoreError as exc:  # the master password of QGIS refused: nothing is wrong with the account
            raise CloudAccountError(str(exc)) from exc

    def _account_request(self, path, body=None):
        if self._busy:
            raise ValueError('Account operation in progress')
        self._busy, self._refused = True, ''
        self._actions()
        try:
            data, refused = json.dumps(body).encode() if body is not None else None, ''
            for _ in range(2):  # refused at the door (401) though its dates are good, the session is renewed: once
                session = self._session(refused)
                reply = fetch(session.origin + path, body=data, headers={
                    'Authorization': 'Bearer ' + session.access_token, 'Content-Type': 'application/json'
                }, max_bytes=100_000, timeout_ms=15000)
                if self._detached or session.origin != self._origin():
                    raise CloudAccountError(_tr('The Cloud account page was closed.'))
                if reply.status != 401:
                    break
                refused = session.access_token
            return _json(reply, path)
        except ReconnectRequired:
            self._expired = True
            self._status = {}
            raise
        except CloudAccountError as exc:
            self._refused = exc.code
            raise
        except (HttpFailure, _Unreachable):
            raise CloudAccountError(_tr('FilterMate Cloud could not be reached. Check your connection, then try again.')) from None
        finally:
            self._busy = False
            try:
                self._actions()
            except RuntimeError:  # the page was deleted while the request waited (a nested event loop)
                pass

    def _asked_here(self, *request):
        """``_account_request`` for a button whose answer opens a window: not once the settings are closed."""
        value = self._account_request(*request)
        if self._put_away:
            raise CloudAccountError(_tr('The Cloud account page was closed.'))
        return value

    def _remove(self):
        if self._busy:
            return
        origin = self._origin()
        authcfg = cloud_ref(origin)
        session, reached = None, True
        try:
            session = self._kept(authcfg, origin)
        except KeyStoreError as exc:  # out of reach, it stays open at the service, and in QGIS under no name: only if asked
            reached = False
            if not self._leaves_it_open(str(exc)):
                self._failed(str(exc))
                return
        if self._before_change and self._before_change(origin) is False:
            self._failed(_tr('The current conversation could not be closed. Try again.'))
            return
        set_cloud_ref(origin, '')
        self._forget()
        self.account_changed.emit()
        self._actions()
        remote = False
        self._busy = True
        self._actions()
        try:
            remote = session is not None and fetch(**_logout(session)).status in (200, 204)
        except (ValueError, HttpFailure):
            pass
        finally:
            if reached:  # else its master password would be asked for again
                self._discard(authcfg, origin)
            self._busy = False
            self._actions()
        self.note.setText(_tr('Signed out of FilterMate Cloud.') if remote else
                          _tr('Signed out of QGIS. Check active sessions in the browser if needed.'))

    def _leaves_it_open(self, why):
        """Whether to sign out of QGIS alone: ``why`` its authentication database is closed, for good when its master
        password is forgotten."""
        from ...ui.widgets.agent_panel import ask_plain
        return ask_plain(self, _tr('Sign out'), '{}\n\n{}'.format(why, _tr(
            'Sign out of QGIS only? The session stays open at FilterMate Cloud until you close it in your account on the '
            'site.')))

    @staticmethod
    def _discard(ref, origin):
        try:
            Session.load(read_key(ref), origin)
            delete_own_key(ref)
        except (ValueError, KeyStoreError):
            pass

    def refresh(self):
        """Read the profile again (``GET /v1/me``) and say it; True when it was read and said, False after the words of
        a failure (``status`` may then still hold the profile read before)."""
        from ...ui.widgets.agent_units_gauge import number_left
        self._read = False
        ref = cloud_ref(self._origin())
        try:
            value = self._account_request('/v1/me')
            plans = value.get('plans')
            value['plans'] = [plan for plan in plans if isinstance(plan, dict) and isinstance(plan.get('code'), str)] \
                if isinstance(plans, list) else []  # what the page reads of them again and again
            self._status, self._expired = value, False
            remember_service(self._origin(), value, ref)
            self._read_legal()
            state, left = value.get('subscription_status'), balance(value)
            if value.get('withdrawn') is True:  # whatever Stripe still says of it
                words = self._withdrawn_words()
            elif state in SUBSCRIBED and value.get('plan'):
                words = _tr('Subscription: {} · {} units remaining').format(
                    self._plan_name(value), number_left(float(value['remaining_units'])))
                if value.get('cancel_at_period_end'):
                    # Time offered may end after the period under way (free_ends_at): the subscription stops there.
                    words += '\n' + _tr('Cancellation scheduled for {}.').format(
                        self._date(value.get('free_ends_at') or value['period_ends_at']))
                if value.get('renewal_pending'):
                    words += '\n' + self._renewal_words()
            elif state in SUBSCRIBED:  # the period is not paid yet: no plan, and none to sell to it
                words = self._unpaid_words()
            elif self._unfinished(value):
                words = _tr('The first payment of your subscription is not finished. Go on with it or give it up in your '
                            'account on the FilterMate Cloud site.')
            elif value.get('checkout_processing') is True:
                words = _tr('Payment is being confirmed. Refresh your account after Checkout.')
            elif state in PAYMENT_DUE:
                words = _tr('Check your payment in the billing portal.')
            elif left is not None:
                words = self._trial_words(value, left)
            elif value.get('checkout_pending'):
                words = _tr('Payment is being confirmed. Refresh your account after Checkout.')
            elif value.get('checkout_available'):
                words = _tr('Connected. Choose an offer to activate the hosted agent.')
            else:
                words = _sales_closed_words(value)
            email = value.get('email')
            if value.get('checkout_available') and value.get('billing_test_mode'):
                words += '\n' + _tr('Test billing. No real payment is collected.')
            self.note.setText((_tr('Signed in as {}').format(str(email)[:254]) + '\n' if email else '') + words)
            self._actions()
            self._read = True
            self.account_read.emit()
            return True
        except (ValueError, KeyStoreError, TypeError, KeyError, OSError, OverflowError) as exc:
            # OverflowError: units or a date out of the range of a float or of the clock
            try:
                self.note.setText(str(exc) if getattr(exc, 'cloud_public', False) else
                                  _tr('The Cloud account could not be refreshed. Try again.'))
            except RuntimeError:  # the page was deleted while the account was read (a nested event loop)
                pass
            return False

    def refresh_when_open(self):
        if (self.isVisible() and not self._detached and not self._busy and not self._status and not self.expired
                and self.refresh_button.isEnabled()):
            self.refresh()

    def _profile(self):
        try:
            session = Session.load(read_key(cloud_ref(self._origin())), self._origin())
            if not QDesktopServices.openUrl(QUrl(session.issuer + '/account/')):
                raise ValueError()
        except KeyStoreError as exc:
            self.note.setText(str(exc))
        except ValueError:
            self.note.setText(_tr('The account profile could not be opened.'))

    def _copy_reference(self):
        reference = self._status.get('account_reference', '')
        if isinstance(reference, str) and len(reference) == 64 and all(char in '0123456789abcdef' for char in reference):
            QApplication.clipboard().setText(reference)
            self.note.setText(_tr('Support reference copied.'))

    def _support(self):
        if self._has_support():
            QDesktopServices.openUrl(QUrl(service_url(self._origin()) + '/account/help'))

    def _read_legal(self):
        """An account signed in before the service named its pages never read the public document: once, quietly."""
        from .cloud_usage_reader import read_document  # here: the tests of the controller load this file without it
        read_document(self._origin(), self._legal_read)

    def _legal_read(self):
        try:
            self._actions()
            self.account_read.emit()
        except RuntimeError:  # the page was deleted while the document was on its way
            pass

    def _has_support(self):
        """/account/help answers 404 without an address of support: only when the service said it has one. A suspended
        account is refused its profile (403), so what an earlier reading said holds for it, even of another opening of
        the settings; never read, it has « My account on the site », whose pages give the address when there is one."""
        said = self._status.get('support_available')
        if isinstance(said, bool):
            return said
        return self._refused in SUSPENDED and support_announced(self._origin())

    def _site(self):
        """The account on the site: what is paid, given up or closed there, which QGIS has no button for."""
        address = service_url(self._origin()) + '/compte'
        if not QDesktopServices.openUrl(QUrl(address)):
            self.address.set_address(address)
            self.note.setText(_tr('The browser could not be opened.'))

    def _library(self, favorites, recipes_changed):
        try:
            Session.load(read_key(cloud_ref(self._origin())), self._origin())
        except KeyStoreError as exc:
            self.note.setText(str(exc))
            return
        except (ValueError, RuntimeError):
            self.note.setText(_tr('Connect to your account, then refresh it.'))
            return
        from ...ui.dialogs.cloud_library import CloudLibraryDialog
        dialog = CloudLibraryDialog(self._account_request, self._origin, favorites, recipes_changed, self)
        QTimer.singleShot(0, dialog.refresh)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    @staticmethod
    def _date(timestamp):
        return datetime.fromtimestamp(int(timestamp)).strftime('%Y-%m-%d %H:%M') if timestamp else '—'

    @staticmethod
    def _plan_name(status):
        """The plan by the name it is sold under; by its code when the service does not list it."""
        names = {plan.get('code'): plan.get('name') for plan in status.get('plans') or () if isinstance(plan, dict)}
        return str(names.get(status['plan']) or status['plan'])[:32]

    @staticmethod
    def _trial_words(status, left):
        """The trial of an account without a subscription, as the gauge reads it (``cloud_usage.balance``): units given
        once, without an end, and what comes after them."""
        from ...ui.widgets.agent_units_gauge import number, number_left
        for_sale = status.get('checkout_available') is True
        if left.left <= 0:
            words = QCoreApplication.translate('AgentChat', 'The trial credit of this account is used up.')
            after = (_tr('Choose a plan to go on with the agent.') if for_sale
                     else _sales_closed_words(status))
        else:
            words = _tr('Trial: {} units left of {}.').format(number_left(left.left), number(left.limit))
            after = (_tr('Once they are used, the agent stops until you choose a plan.') if for_sale
                     else _tr('Once they are used, the agent stops until an offer has a place left.') if offers_full(status)
                     else _tr('Once they are used, the agent stops until new subscriptions open.'))
            if status.get('trial_paused') is True:
                after = QCoreApplication.translate(
                    'AgentChat', 'The trials of FilterMate Cloud are paused until next month; your credit is kept.')
        if status.get('checkout_pending'):
            after = _tr('Payment is being confirmed. Refresh your account after Checkout.')
        # A trial with units left and none the agent answers for, though not paused: the service has no model to ask.
        units = status.get('trial_units')
        if left.left > 0 and type(units) in (int, float) and units == 0 and status.get('trial_paused') is not True:
            after = '{} {}'.format(
                QCoreApplication.translate('AgentChat', 'The agent of FilterMate Cloud is out of service for now.'),
                QCoreApplication.translate('AgentChat', 'Nothing is wrong on your side. Try again later.'))
        return words + '\n' + after

    @staticmethod
    def _unfinished(status):
        """A first payment refused, or that waits for the bank: its page is still open."""
        return status.get('subscription_status') == 'incomplete' and bool(status.get('checkout_pending'))

    @staticmethod
    def _withdrawn_words():
        """The customer withdrew from the contract: the subscription is over for the service, before Stripe says so."""
        return _tr('You withdrew from this subscription: the agent no longer answers for it.')

    @staticmethod
    def _unpaid_words():
        """A subscription in good standing whose period is not paid yet: the service names no plan until it is."""
        return '{}\n{}'.format(
            QCoreApplication.translate('AgentChat',
                                       'The payment of this period of your subscription is not confirmed yet.'),
            _tr('Its units open with the payment, usually within an hour. Refresh your account then.'))

    @staticmethod
    def _renewal_words():
        """The month is renewed and its payment is still to come, about an hour later (``renewal_pending``)."""
        return _tr('Renewal under way: part of the units of the month are open, the rest follow once it is paid.')

    def _usage(self):
        def written(amount, digits=2):
            return QLocale().toString(int(amount) / MICRO_USD_PER_UNIT, 'f', digits)
        ref = cloud_ref(self._origin())
        try:
            usage = self._asked_here('/v1/usage')
            remember_service(self._origin(), usage, ref)
            self.account_read.emit()
            dialog = QDialog(self)
            dialog.setWindowTitle(_tr('FilterMate Cloud usage'))
            dialog.resize(640, 380)
            layout = QVBoxLayout(dialog)
            limit, spent, reserved, remaining = (int(usage[key]) for key in (
                'limit_micro_usd', 'spent_micro_usd', 'reserved_micro_usd', 'remaining_micro_usd'))
            left = balance(usage)
            if limit:
                words = _tr('{} units available out of {} · {} used · {} reserved').format(
                    *map(written, (remaining, limit, spent, reserved)))
                words += '\n' + _tr('Current period ends {} (local time).').format(self._date(usage['period_ends_at']))
                if usage.get('renewal_pending'):
                    # The quota read is a part of the month: how much of it is used says nothing of the month.
                    words += '\n' + self._renewal_words()
                elif remaining <= 0:
                    words += '\n' + _tr('The quota is currently exhausted.')
                elif spent >= limit * 0.9:
                    words += '\n' + _tr('You have used at least 90% of your quota.')
                elif spent >= limit * 0.7:
                    words += '\n' + _tr('You have used at least 70% of your quota.')
            elif usage.get('withdrawn') is True:
                words = self._withdrawn_words()
            elif usage.get('subscription_status') in SUBSCRIBED and not usage.get('plan'):
                words = self._unpaid_words()
            elif left is not None:
                words = self._trial_words(usage, left)
            else:
                words = _tr('There is no current paid quota.')
            summary = QLabel(words, dialog)
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setWordWrap(True)
            layout.addWidget(summary)
            table = QTreeWidget(dialog)
            table.setRootIsDecorated(False)
            table.setHeaderLabels([_tr('Model calls (local time)'), _tr('Model'), _tr('Units'), _tr('Status')])
            for call in usage['calls'][:30]:
                pending = call['state'] != 'settled'
                amount = call['reserved_amount'] if pending else call['charged_amount']
                state = (_tr('Pending') if pending else _tr('Confirmed') if call['usage_confirmed']
                         else _tr('Estimated') if amount else _tr('No charge'))
                QTreeWidgetItem(table, [self._date(call['created_at']), str(call['model'])[:80], written(amount or 0, 4), state])
            for column in range(3):
                table.resizeColumnToContents(column)
            layout.addWidget(table)
            close = QPushButton(_tr('Close'), dialog)
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            dialog.exec()
            dialog.deleteLater()
        except (ValueError, RuntimeError, TypeError, KeyError, OverflowError, OSError) as exc:
            self.note.setText(str(exc) if getattr(exc, 'cloud_public', False) else
                              _tr('The usage report could not be opened. Check your connection and account.'))

    def _billing(self, plan):
        try:
            path = '/v1/billing/checkout' if plan else '/v1/billing/portal'
            value = self._asked_here(path, {'plan': plan} if plan else {})
            if not isinstance(value['url'], str):
                raise ValueError()
            stripe = 'https://checkout.stripe.com' if plan else 'https://billing.stripe.com'
            ours = bool(plan) and _on_the_service(value['url'], self._origin())
            if not ours and not _on_the_service(value['url'], stripe):
                raise ValueError()
            if not QDesktopServices.openUrl(QUrl(value['url'])):
                raise ValueError()
            self.note.setText(_tr('Complete the operation in your browser, then refresh your account.') if ours else
                              _tr('Complete the operation in Stripe, then refresh your account.'))
        except (ValueError, KeyStoreError, KeyError, TypeError) as exc:
            if getattr(exc, 'code', '') == 'sales_full' and self.refresh() and not self._status.get('checkout_available'):
                return  # the last place went between the reading and the click: all are full, and the account says so
            self.note.setText(str(exc) if getattr(exc, 'cloud_public', False) else
                              _tr('The billing page could not open. Connect and check your subscription.'))
