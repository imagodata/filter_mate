# -*- coding: utf-8 -*-
"""One bounded, cancellable transcription POST. Loopback audio never goes through a network proxy."""
import ipaddress

from qgis.core import QgsNetworkAccessManager
from qgis.PyQt.QtCore import QByteArray, QObject, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from ...core.agent.providers.base import error_from_response
from ...core.agent.speech import MAX_RESPONSE_BYTES, transcription_text


class SpeechRequest(QObject):
    """``describe(error)``: the words of a refusal (a ``ProviderError``), when the caller knows the service better
    than "HTTP 402: …" (FilterMate Cloud and its refusals for the account, the plan or the month).

    ``renewed()``: the same recording with the session of the account renewed, sent once when the service refuses the
    session (401, at its door: nothing was counted), instead of losing what was said."""

    def __init__(self, request, callback, parent=None, timeout_ms=120000, describe=None, renewed=None):
        super().__init__(parent)
        self._callback, self._body, self._over = callback, bytearray(), False
        self._describe, self._renewed = describe, renewed
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._finish('', 'The transcription service took too long to answer.'))
        self._timer.start(timeout_ms)
        self._post(request)

    def _post(self, request):
        authorization = request.headers.get('Authorization', '')
        self._key = authorization[len('Bearer '):] if authorization.startswith('Bearer ') else authorization
        query = QNetworkRequest(QUrl(request.url))
        for name, value in request.headers.items():
            query.setRawHeader(name.encode('ascii'), value.encode('utf-8'))
        query.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                           QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        query.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        host = QUrl(request.url).host()
        try:
            local = host == 'localhost' or ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host == 'localhost'
        if local:
            self._manager = QNetworkAccessManager(self)
            self._manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        else:
            self._manager = QgsNetworkAccessManager.instance()
        self._reply = self._manager.post(query, QByteArray(request.body))
        self._reply.setReadBufferSize(MAX_RESPONSE_BYTES + 1)
        self._reply.readyRead.connect(self._read)
        self._reply.finished.connect(self._finished)

    def _again(self, renewed):
        try:
            request = None if self._over else renewed()  # renewed in an event loop: it may be given up meanwhile
        except (ValueError, RuntimeError) as exc:
            self._finish('', str(exc))
            return
        if not self._over:
            self._reply.deleteLater()
            self._body.clear()
            self._post(request)

    def _read(self):
        if self._over:
            return
        chunk = self._reply.read(MAX_RESPONSE_BYTES - len(self._body) + 1)
        if chunk:
            self._body.extend(bytes(chunk))
        if len(self._body) > MAX_RESPONSE_BYTES:
            self._finish('', 'The transcription response is too large.')

    def _finished(self):
        if self._over:
            return
        self._read()
        if self._over:
            return
        status = self._reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if isinstance(status, int) and 300 <= status < 400:
            self._finish('', 'The transcription service redirected the request. Check its address in Microphone settings.')
        elif status == 401 and self._renewed is not None:
            renewed, self._renewed = self._renewed, None
            QTimer.singleShot(0, lambda: self._again(renewed))  # out of the signal of the reply
        elif isinstance(status, int) and status >= 400:
            headers = {bytes(name).decode('latin-1'): bytes(value).decode('latin-1')
                       for name, value in self._reply.rawHeaderPairs()}
            error = error_from_response(status, bytes(self._body), headers)
            self._finish('', self._describe(error) if self._describe is not None
                         else f'HTTP {status}: ' + error.message)
        elif self._reply.error() != QNetworkReply.NetworkError.NoError:
            self._finish('', 'The transcription service could not be reached. Check its address and connection.')
        else:
            try:
                text = transcription_text(bytes(self._body))
            except ValueError as exc:
                self._finish('', str(exc))
            else:
                self._finish(text, '')

    def _finish(self, text, error):
        if self._over:
            return
        self._over = True
        callback, self._callback = self._callback, None
        if self._key:
            error = error.replace(self._key, '…')
        self._key = ''
        self._describe = self._renewed = None
        self._timer.stop()
        self._body.clear()
        self._reply.abort()
        self._reply.deleteLater()
        self.deleteLater()
        if callback is not None:
            callback(text, error)

    def abort(self):
        self._callback = None
        self._finish('', '')
