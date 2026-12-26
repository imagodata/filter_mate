# -*- coding: utf-8 -*-
"""Personal cloud login with system browser and PKCE; no extra plugin dependency."""
from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import urlencode, urlsplit

from qgis.PyQt.QtCore import QByteArray, QCoreApplication, QObject, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtNetwork import QHostAddress, QNetworkAccessManager, QNetworkRequest, QTcpServer
from qgis.PyQt.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QPushButton, QVBoxLayout, QWidget

from ...core.agent.cloud_session import (
    DEFAULT_URL, SUBSCRIBED, Discovery, Login, Session, service_url, trial_units,
)
from .bounded_http import HttpFailure, _qgis_proxy_factory, fetch
from .settings import KeyStoreError, cloud_ref, delete_own_key, read_key, remember_service, set_cloud_ref, store_key


def _tr(text):
    return QCoreApplication.translate('AgentPanel', text)


class CloudAccountError(ValueError):
    cloud_public = True


class ReconnectRequired(CloudAccountError):
    sign_in_again = True  # read by the provider (core cannot import this module): the session is over


def _stored_session(secret, origin):
    """The session kept in QGIS; one that cannot be read (signed out, damaged) is a session to open again."""
    try:
        return Session.load(secret, origin)
    except ValueError:
        raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.')) from None


def _json(reply):
    if reply.status != 200:
        try:
            code = json.loads(reply.content)['error']['code']
        except (ValueError, KeyError, TypeError, RecursionError):
            code = None
        if code == 'library_version_conflict':
            raise CloudAccountError(_tr('This item changed on another device. Refresh the library before updating it.'))
        if code == 'library_limit_reached' or code == 'library_plan_required':
            raise CloudAccountError(_tr('Your current plan has no space for this item.'))
        if code == 'invalid_library_content':
            raise CloudAccountError(_tr('This item exceeds the library limits or uses unsupported content.'))
        if reply.status == 401:
            raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.'))
        if code == 'sales_not_open':
            raise CloudAccountError(_tr('New subscriptions are currently closed.'))
        if code == 'account_suspended':
            raise CloudAccountError(_tr('This Cloud account has been suspended. Contact support.'))
        raise CloudAccountError(_tr('The service could not complete this request. Check your account and try again.'))
    try:
        value = json.loads(reply.content)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, TypeError, RecursionError):
        raise ValueError(_tr('The service returned an unreadable answer.')) from None


_REFRESHING = set()


def refreshed_secret(values, secret):
    """Refresh before a paid turn and persist rotated credentials in QgsAuthManager."""
    session = _stored_session(secret, values.target)
    if not session.expired():
        return secret
    if values.authcfg in _REFRESHING:
        raise ValueError(_tr('Your session is being refreshed. Try again in a moment.'))
    _REFRESHING.add(values.authcfg)
    try:
        reply = fetch(session.token_endpoint, body=urlencode({
            'grant_type': 'refresh_token', 'client_id': session.client_id, 'refresh_token': session.refresh_token
        }).encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'}, max_bytes=100_000, timeout_ms=15000)
        if reply.status in (400, 401):
            raise ReconnectRequired(_tr('Your Cloud session expired. Sign in again.'))
        renewed = Session.from_tokens(session.discovery(), _json(reply), previous_refresh=session.refresh_token)
        if cloud_ref(values.target) != values.authcfg:
            raise ReconnectRequired(_tr('Your Cloud session changed. Sign in again.'))
        serialized = renewed.serialize()
        store_key(serialized, values.authcfg)
        return serialized
    except HttpFailure:
        raise ValueError(_tr('The identity service did not answer.')) from None
    finally:
        _REFRESHING.discard(values.authcfg)


def logout_secret(secret, origin):
    session = Session.load(secret, origin)
    reply = fetch(session.issuer + '/protocol/openid-connect/logout', body=urlencode({
        'client_id': session.client_id, 'refresh_token': session.refresh_token
    }).encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'}, max_bytes=100_000, timeout_ms=5000)
    return reply.status in (200, 204)


def access_token_source(values):
    """Refresh each model step, including long tool loops and reused conversations."""
    def current():
        if cloud_ref(values.target) != values.authcfg:
            raise ReconnectRequired(_tr('Your Cloud session changed. Sign in again.'))
        return _stored_session(refreshed_secret(values, read_key(values.authcfg)), values.target).access_token
    return current


class CloudLogin(QObject):
    completed = pyqtSignal(str)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, parent=None, browser=None):
        super().__init__(parent)
        self.browser = browser or QDesktopServices.openUrl
        self.manager = QNetworkAccessManager(self)
        self.proxy = _qgis_proxy_factory()
        self.manager.setProxyFactory(self.proxy)
        self.server = QTcpServer(self)
        self.server.setMaxPendingConnections(4)
        self.server.newConnection.connect(self._connections)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self._fail(_tr('Sign-in timed out. Connect again.')))
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._fail(_tr('The identity service did not answer.')))
        self.reply = None
        self.active = False
        self.flow = None
        self.buffers = {}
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
        self.timer.start(180_000)
        self._request(self.origin + '/.well-known/filtermate-agent', self._discovered)

    def cancel(self):
        self.active = False
        self.flow = None
        self.timer.stop()
        self.deadline.stop()
        self.server.close()
        if self.reply is not None:
            self.reply.abort()
            self.reply.deleteLater()
            self.reply = None
        for socket in list(self.buffers):
            socket.abort()
            socket.deleteLater()
        self.buffers.clear()

    def _fail(self, text):
        if self.active:
            self.cancel()
            self.failed.emit(text)

    def _request(self, url, callback, form=None):
        request = QNetworkRequest(QUrl(url))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        if form is None:
            reply = self.manager.get(request)
        else:
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/x-www-form-urlencoded')
            reply = self.manager.post(request, QByteArray(urlencode(form).encode()))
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
                value = json.loads(received)
                callback(value)
            except (ValueError, TypeError, KeyError, RecursionError):
                self._fail(_tr('The identity service returned an invalid answer.'))
        reply.readyRead.connect(read)
        reply.finished.connect(finished)
        self.deadline.start(15000)

    def _discovered(self, value):
        discovery = Discovery.read(value, self.origin)
        self.trial_units = trial_units(value)
        remember_service(self.origin, value)
        if not self.server.listen(QHostAddress('127.0.0.1'), 0):
            self._fail(_tr('The local sign-in callback could not start.'))
            return
        self.flow = Login(discovery, self.server.serverPort())
        if not self.browser(QUrl(self.flow.authorization_url(self.prompt))):
            self._fail(_tr('The browser could not be opened.'))

    def _connections(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            self.buffers[socket] = bytearray()
            socket.readyRead.connect(lambda socket=socket: self._callback(socket))
            socket.disconnected.connect(lambda socket=socket: self.buffers.pop(socket, None))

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
        except (ValueError, UnicodeError):
            socket.write(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            socket.disconnectFromHost()
            return
        page = b'FilterMate: return to QGIS.'
        socket.write(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n'
                     b'Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n'
                     b'Content-Security-Policy: default-src \'none\'\r\n'
                     b'Connection: close\r\nContent-Length: ' + str(len(page)).encode() + b'\r\n\r\n' + page)
        socket.disconnectFromHost()
        self.buffers.pop(socket, None)
        self.server.close()
        if form is None:
            self.cancel()
            self.cancelled.emit()
            return
        self._request(self.flow.discovery.token_endpoint, self._tokens, form)

    def _tokens(self, value):
        session = Session.from_tokens(self.flow.discovery, value)
        self.cancel()
        self.completed.emit(session.serialize())


class CloudAccountWidget(QWidget):
    """Independent Cloud account actions, with credentials kept in QgsAuthManager."""
    account_changed = pyqtSignal()

    def __init__(self, origin, parent=None, before_change=None):
        super().__init__(parent)
        self._origin = origin
        self._before_change = before_change
        self._status = {}
        self._expired = False
        self._read = False
        self._detached = False
        self._busy = False
        self.login = CloudLogin(self)
        self.login.completed.connect(self._connected)
        self.login.failed.connect(self._failed)
        self.login.cancelled.connect(self._cancel_sign_in)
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
        offers = QHBoxLayout()
        self.essential_button = QPushButton(self)
        self.pro_button = QPushButton(self)
        self.checkout_buttons = {'essential': self.essential_button, 'pro': self.pro_button}
        self.manage_button = QPushButton(_tr('Manage billing'), self)
        for button in (self.essential_button, self.pro_button, self.manage_button):
            offers.addWidget(button)
        layout.addLayout(offers)
        self.connect_button.clicked.connect(self.sign_in)
        self.register_button.clicked.connect(lambda: self._connect('create'))
        self.cancel_button.clicked.connect(self._cancel_sign_in)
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
        self.library_button = QPushButton(_tr('Cloud library…'), self)
        self.library_button.hide()
        account_tools.addWidget(self.profile_button)
        account_tools.addWidget(self.usage_button)
        account_tools.addWidget(self.library_button)
        account_tools.addWidget(self.reference_button)
        account_tools.addWidget(self.support_button)
        account_tools.addStretch()
        layout.addLayout(account_tools)
        self.profile_button.clicked.connect(self._profile)
        self.reference_button.clicked.connect(self._copy_reference)
        self.support_button.clicked.connect(self._support)
        self.usage_button.clicked.connect(self._usage)
        layout.addStretch()
        self._actions()

    def enable_library(self, favorites, recipes_changed):
        self.library_button.show()
        self.library_button.clicked.connect(lambda: self._library(favorites, recipes_changed))

    def cancel(self):
        self.login.cancel()
        self._actions()

    def _cancel_sign_in(self):
        self.cancel()
        self._initial_note()

    def close_account_page(self):
        self._detached = True
        self.cancel()

    def destination_changed(self):
        destination = self._origin()
        if destination != getattr(self, '_shown_origin', None):
            self._shown_origin = destination
            self._status, self._expired = {}, False
            self.cancel()
            self._initial_note()

    def _actions(self):
        has_session = bool(cloud_ref(self._origin()))
        available = has_session and not self._expired and not self.login.active
        self.connect_button.setText(_tr('Reconnect') if self._expired else _tr('Change account') if has_session
                                    else _tr('Connect FilterMate'))
        self.connect_button.setEnabled(not self.login.active and not self._busy)
        self.register_button.setVisible(not has_session)
        self.register_button.setEnabled(not self.login.active and not self._busy)
        self.cancel_button.setVisible(self.login.active)
        for button in (self.refresh_button, self.profile_button, self.usage_button, self.library_button):
            button.setEnabled(available and not self._busy)
        self.remove_button.setEnabled(has_session and not self._busy and not self.login.active)
        self.manage_button.setEnabled(available and self._status.get('portal_available') is True and not self._busy)
        self.reference_button.setVisible(bool(self._status.get('account_reference')))
        self.support_button.setVisible(self._status.get('support_available') is True)
        self.reference_button.setEnabled(available and not self._busy)
        offers = {item['code']: item for item in self._status.get('plans', []) if isinstance(item, dict) and 'code' in item}
        for code, button in self.checkout_buttons.items():
            label = offers.get(code)
            visible = bool(label and self._status.get('checkout_available') is True)
            button.setVisible(visible)
            button.setEnabled(available and not self._busy)
            if visible:
                try:
                    button.setText(_tr('{} · €{:.2f}/month excl. tax').format(
                        str(label['name'])[:32], int(label['monthly_eur_cents_ex_tax']) / 100))
                except (KeyError, ValueError, TypeError, OverflowError):  # OverflowError: a price no float holds
                    button.hide()

    # What the welcome of AGENT reads of the account (ui/controllers/agent_welcome_cloud.py): it signs in and reads the
    # account through this widget, never shown there, and says its words in the welcome.

    @property
    def signed_in(self):
        """A session is kept for this service; it may have expired (``expired``)."""
        return bool(cloud_ref(self._origin()))

    @property
    def expired(self):
        """The service said the session is over: sign in again."""
        return self._expired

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
            self._status, self._expired, self._read = {}, False, False

    def sign_in(self):
        """Connect FilterMate: the sign-in in the browser, the session kept in the QGIS authentication database."""
        self._connect('login' if cloud_ref(self._origin()) else '')

    def _initial_note(self):
        self.note.setText(_tr('Cloud session saved. Refresh your account.') if cloud_ref(self._origin())
                          else _tr('Sign in in your browser. The session is kept in the QGIS authentication database.'))

    def _connect(self, prompt=''):
        self._read = False
        self.note.setText(_tr('Finish signing in in your browser, then return to QGIS.'))
        self.login.start(self._origin(), prompt)
        self._actions()

    def _connected(self, secret):
        origin = self.login.origin
        if self._detached or origin != self._origin():
            # The page closed, or another FilterMate Cloud set up meanwhile: nothing stored, and the note no longer
            # asks to finish signing in.
            self._actions()
            self._initial_note()
            return
        old = cloud_ref(origin)
        try:
            Session.load(secret, origin)
            if self._before_change and self._before_change(origin) is False:
                raise CloudAccountError(_tr('The current conversation could not be closed. Try again.'))
            # A new reference separates this account's conversations from all previous sessions.
            authcfg = store_key(secret)
            set_cloud_ref(origin, authcfg)
            self._discard(old, origin)
        except (ValueError, KeyStoreError) as exc:
            self._failed(str(exc))
            return
        self._status, self._expired = {}, False
        self.account_changed.emit()
        self._actions()
        self.note.setText(_tr('Cloud session saved. Refresh your account.'))
        self.refresh()

    def _failed(self, text):
        self._actions()
        self.note.setText(text)

    def _session(self):
        from .settings import AgentSettings
        origin = self._origin()
        ref = cloud_ref(origin)
        values = AgentSettings(base_url=origin, authcfg=ref)
        return Session.load(refreshed_secret(values, read_key(ref)), origin)

    def _account_request(self, path, body=None):
        if self._busy:
            raise ValueError('Account operation in progress')
        self._busy = True
        self._actions()
        try:
            session = self._session()
            data = json.dumps(body).encode() if body is not None else None
            reply = fetch(session.origin + path, body=data, headers={
                'Authorization': 'Bearer ' + session.access_token, 'Content-Type': 'application/json'
            }, max_bytes=100_000, timeout_ms=15000)
            if self._detached or session.origin != self._origin():
                raise CloudAccountError(_tr('The Cloud account page was closed.'))
            return _json(reply)
        except ReconnectRequired:
            self._expired = True
            self._status = {}
            raise
        except HttpFailure:
            raise CloudAccountError(_tr('The service could not complete this request. Check your account and try again.')) from None
        finally:
            self._busy = False
            try:
                self._actions()
            except RuntimeError:  # the page was deleted while the request waited (a nested event loop)
                pass

    def _remove(self):
        if self._busy:
            return
        origin = self._origin()
        authcfg = cloud_ref(origin)
        if self._before_change and self._before_change(origin) is False:
            self._failed(_tr('The current conversation could not be closed. Try again.'))
            return
        set_cloud_ref(origin, '')
        self._status, self._expired = {}, False
        self.account_changed.emit()
        self._actions()
        remote = False
        self._busy = True
        self._actions()
        try:
            remote = logout_secret(read_key(authcfg), origin)
        except (ValueError, KeyStoreError, HttpFailure):
            pass
        finally:
            self._discard(authcfg, origin)
            self._busy = False
            self._actions()
        self.note.setText(_tr('Signed out of FilterMate Cloud.') if remote else
                          _tr('Signed out of QGIS. Check active sessions in the browser if needed.'))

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
        self._read = False
        try:
            value = self._account_request('/v1/me')
            self._status, self._expired = value, False
            remember_service(self._origin(), value)
            state = value.get('subscription_status')
            if state in SUBSCRIBED and value.get('plan'):
                words = _tr('Subscription: {} · {} units remaining').format(
                    str(value['plan'])[:20], round(float(value['remaining_units']), 2))
                if value.get('cancel_at_period_end'):
                    # Time offered may end after the period under way (free_ends_at): the subscription stops there.
                    words += '\n' + _tr('Cancellation scheduled for {}.').format(
                        self._date(value.get('free_ends_at') or value['period_ends_at']))
                if value.get('renewal_pending'):
                    words += '\n' + self._renewal_words()
            elif state in ('incomplete', 'past_due', 'unpaid', 'paused'):  # paused: time offered ended without a card
                words = _tr('Check your payment in the billing portal.')
            elif value.get('checkout_pending'):
                words = _tr('Payment is being confirmed. Refresh your account after Checkout.')
            elif value.get('checkout_available'):
                words = _tr('Connected. Choose an offer to activate the hosted agent.')
            else:
                words = _tr('New subscriptions are currently closed.')
            email = value.get('email')
            if value.get('checkout_available') and value.get('billing_test_mode'):
                words += '\n' + _tr('Test billing. No real payment is collected.')
            self.note.setText((_tr('Signed in as {}').format(str(email)[:254]) + '\n' if email else '') + words)
            self._actions()
            self._read = True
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
        if self.isVisible() and not self._detached and not self._busy and not self._status and self.refresh_button.isEnabled():
            self.refresh()

    def _profile(self):
        try:
            session = Session.load(read_key(cloud_ref(self._origin())), self._origin())
            if not QDesktopServices.openUrl(QUrl(session.issuer + '/account/')):
                raise ValueError()
        except (ValueError, KeyStoreError):
            self.note.setText(_tr('The account profile could not be opened.'))

    def _copy_reference(self):
        reference = self._status.get('account_reference', '')
        if isinstance(reference, str) and len(reference) == 64 and all(char in '0123456789abcdef' for char in reference):
            QApplication.clipboard().setText(reference)
            self.note.setText(_tr('Support reference copied.'))

    def _support(self):
        if self._status.get('support_available') is True:
            QDesktopServices.openUrl(QUrl(service_url(self._origin()) + '/account/help'))

    def _library(self, favorites, recipes_changed):
        try:
            Session.load(read_key(cloud_ref(self._origin())), self._origin())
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
    def _renewal_words():
        """The month is renewed and its payment is still to come, about an hour later (``renewal_pending``)."""
        return _tr('Renewal under way: part of the units of the month are open, the rest follow once it is paid.')

    def _usage(self):
        try:
            usage = self._account_request('/v1/usage')
            dialog = QDialog(self)
            dialog.setWindowTitle(_tr('FilterMate Cloud usage'))
            dialog.resize(640, 380)
            layout = QVBoxLayout(dialog)
            limit, spent, reserved = (int(usage[key]) / 10_000 for key in (
                'limit_micro_usd', 'spent_micro_usd', 'reserved_micro_usd'))
            remaining = int(usage['remaining_micro_usd']) / 10_000
            words = _tr('{:.2f} units available out of {:.2f} · {:.2f} used · {:.2f} reserved').format(remaining, limit, spent, reserved)
            if limit:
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
                QTreeWidgetItem(table, [self._date(call['created_at']), str(call['model'])[:80], '{:.4f}'.format(int(amount or 0) / 10_000), state])
            for column in range(3):
                table.resizeColumnToContents(column)
            layout.addWidget(table)
            close = QPushButton(_tr('Close'), dialog)
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            dialog.exec()
            dialog.deleteLater()
        except (ValueError, RuntimeError, TypeError, KeyError, OverflowError, OSError):
            self.note.setText(_tr('The usage report could not be opened. Check your connection and account.'))

    def _billing(self, plan):
        try:
            path = '/v1/billing/checkout' if plan else '/v1/billing/portal'
            value = self._account_request(path, {'plan': plan} if plan else {})
            url = urlsplit(value['url'])
            host = 'checkout.stripe.com' if plan else 'billing.stripe.com'
            if url.scheme != 'https' or url.hostname != host or url.username or url.password:
                raise ValueError()
            if not QDesktopServices.openUrl(QUrl(value['url'])):
                raise ValueError()
            self.note.setText(_tr('Complete the operation in Stripe, then refresh your account.'))
        except (ValueError, KeyStoreError, KeyError, TypeError) as exc:
            self.note.setText(str(exc) if getattr(exc, 'cloud_public', False) else
                              _tr('The billing page could not open. Connect and check your subscription.'))
