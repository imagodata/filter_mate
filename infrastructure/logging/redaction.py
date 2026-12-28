# -*- coding: utf-8 -*-
"""
Masking of secrets in FilterMate log messages and in what goes to the model of AGENT.

QGIS writes ``password='...'`` in the source of a PostgreSQL layer that has no
authentication config, and several diagnostics log ``layer.source()`` or an
exception that quotes a connection string. :class:`SecretMaskingFilter` is
attached to every FilterMate handler, so the console and ``filtermate.log``
never carry a password whatever the call site logs.

:func:`mask_for_model` is the masking of what a message of Processing, of GDAL or of an
error takes to FilterMate Cloud.
"""

import logging
import re
from typing import Any

_MASK = '***'

_QUOTED = r"'(?:[^'\\]|\\.)*'" + "|" + r'"(?:[^"\\]|\\.)*"'
_BARE = r"""[^\s,;&'")}\]]+"""
# Every way a password is written after "=": quoted, percent-encoded (virtual layer), escaped in XML, in braces (MSSQL,
# ODBC), quoted and cut before its closing quote, or bare
_PASSWORD_VALUE = (_QUOTED + r"|%27(?:(?!%27)[^\n])*(?:%27)?|&apos;(?:(?!&apos;)[^\n])*(?:&apos;)?"
                   r"|&quot;(?:(?!&quot;)[^\n])*(?:&quot;)?|\{[^}\n]*\}?" + r"""|'[^'\n]*$|"[^"\n]*$|""" + _BARE)
# A name starts where no other name runs into it: without this, a long run of "a-a-a-" is read again from each letter.
# In a percent-encoded source it starts after %20, %3F or %26.
_START = r"(?:(?<![\w.\-])|(?<=%20)|(?<=%3F)|(?<=%26))"

# Logs: key=value with any key that ends in password / passwd / pwd (password,
# sslpassword, PGPASSWORD, user_password, pwd...).
_KEY_EQUALS = re.compile(
    r"(?P<key>" + _START + r"[\w.\-]*(?:password|passwd|pwd))(?P<sep>\s*(?:=>?|%3D)\s*)(?P<val>" + _PASSWORD_VALUE + ")",
    re.IGNORECASE,
)
# The names that say a secret is held, as a key of JSON, of a dict or of a list of pairs
_SECRET_KEY = (r"[\w.\-]*(?:password|passwd|pwd|token|secret|api[_\-]?key|signature|secret[_\-]access[_\-]key"
               r"|subscription[_\-]key)")  # nosec B105 - a pattern of key names, not a secret
# Logs: "password": "x" / 'token': 'x' (JSON, dict rendering). The key has to be quoted,
# so that prose such as "Missing password: please configure" is left alone.
_QUOTED_KEY_COLON = re.compile(
    r"""(?P<key>(["'])""" + _SECRET_KEY + r"""\2)(?P<sep>\s*:\s*b?)(?P<val>""" + _QUOTED + ")",
    re.IGNORECASE,
)
# ('password', 'x'), [(b'Authorization', b'Bearer x')]
_PAIR = re.compile(
    r"""(?P<key>[(\[]\s*b?(["'])(?:""" + _SECRET_KEY + r"""|(?:proxy-)?authorization)\2)(?P<sep>\s*,\s*b?)(?P<val>"""
    + _QUOTED + ")", re.IGNORECASE)
# Saved data: only the libpq / QGIS URI form password='x', sslpassword='x', written with no
# space around "=" and not part of a longer name or quoted identifier. An expression such as
# "passwd" = 'abc' or passwd = 'abc' is data, not a connection string.
_URI_PASSWORD = re.compile(
    r"""(?<![\w"'.\-])(?P<key>(?:ssl)?password=)(?P<val>""" + _QUOTED + "|" + _BARE + ")",
    re.IGNORECASE,
)

# credentials in a URL: ://user:***@host (the *** part is masked), the user may be empty. A password may hold "@": it
# ends at the last one before the path, the query or a quote.
_URL_CREDENTIALS = re.compile(
    r"""(://[^\s:/@\[]*:)((?:[^\s@/]|@(?=[^\s@/?#'"]*@))+)(@)""")
# A password that holds "/": what follows the last "@" has to be a host, and "host:8080/" is a port, not a password
_URL_CREDENTIALS_SLASH = re.compile(
    r"""(://[^\s:/@\[?#]+:)(?!\d*[/?#])([^\s'"?#@]+)(@(?=[\w.\-]+(?::\d+)?(?:[/?\s'"]|$)))""")
# The same percent-encoded: ://user%3Ax%40host
_URL_CREDENTIALS_ENCODED = re.compile(
    r"""((?:://|%3A%2F%2F)(?:(?!%3A|%40|%2F)[^\s/:@&'"])*%3A)((?:(?!%40|%2F)[^\s/&'"])+)(%40)""", re.IGNORECASE)

# What follows is a secret up to the end of a parameter, of a header or of a quoted text
_TOKEN = r"""[^\s&'"`<>,;)}\]]"""  # nosec B105 - a pattern, not a secret
# Not a secret: what a message says when there is none
_NOTHING = r"(?!(?:none|null|true|false|yes|no|missing|undefined|required)(?![\w.\-])|<)"
_PARAMETER_START = r"(?:[?&]|&amp;|%3F|%26)"
_VALUE = r"(?P<val>(?:(?!%26)" + _TOKEN + r")"
# A parameter of an address: ?token=x, &sig=x, also percent-encoded in the source of a layer (%3Fkey%3Dx). These short,
# common names count after ? or & only: "key" = 3 and map_get(@m, 'key') are expressions.
_URL_PARAMETER = re.compile(
    r"(?P<key>" + _PARAMETER_START + r"(?:[\w.\-]*(?:token|secret|signature|credential|api[_\-]?key|subscription-key)"
    r"|key|sig|pass|jwt|awsaccesskeyid|key-pair-id)(?:=|%3D))" + _NOTHING + _VALUE + "+)", re.IGNORECASE)
# Any other name that ends in key or pass (authkey of GeoServer, appkey), from 4 characters: foreignKey=ref is not one
_URL_SUFFIX_PARAMETER = re.compile(
    r"(?P<key>" + _PARAMETER_START + r"[\w.\-]*(?:key|pwd|passwd|pass)(?:=|%3D))" + _NOTHING + _VALUE + "{4,})",
    re.IGNORECASE)
# Names that hold other things too (a commune code): from 8 characters
_URL_LONG_PARAMETER = re.compile(
    r"(?P<key>" + _PARAMETER_START + r"(?:auth|code|session|sessionid)(?:=|%3D))" + _VALUE + "{8,})", re.IGNORECASE)
# The same out of an address, written with no space around "=": the names that say what they hold...
_NAMES = r"(?:access_token|refresh_token|id_token|token|client_secret|api_?key|signature|accountkey|sharedaccesssignature)"
_BARE_PARAMETER = re.compile(
    r"""(?<![\w"'.\-])(?P<key>""" + _NAMES + r"=)" + _NOTHING + r"(?P<val>" + _TOKEN + r"+)", re.IGNORECASE)
# ...the same quoted. token='abc' may be a filter: 8 characters with a digit among them make it a key
_QUOTED_PARAMETER = re.compile(
    r"""(?<![\w"'.\-])(?P<key>(?:""" + _NAMES + r"""|secret)=)"""
    r"""(?P<val>'(?=[^'\n]*\d)[^'\s]{8,}'|"(?=[^"\n]*\d)[^"\s]{8,}")""", re.IGNORECASE)
# In the source of a layer (url='...' token='x') a quoted value is never a filter
_DATA_SOURCE = re.compile(r"""\burl=['"]""", re.IGNORECASE)
_SOURCE_PARAMETER = re.compile(
    r"""(?<![\w"'.\-])(?P<key>(?:""" + _NAMES + r"""|secret)=)(?P<val>""" + _QUOTED + ")", re.IGNORECASE)
# ...and key / sig / secret, when the value looks like a key: 8 characters or more with a letter and a digit, and not
# a name followed by a number (commune_2024)
_BARE_SHORT_NAME = re.compile(
    r"""(?<![\w"'.\-])(?P<key>(?:key|sig|secret)=)(?![A-Za-z]+(?:_[A-Za-z]+)*_\d+(?![\w\-]))"""
    r"""(?P<val>(?=[A-Za-z._~+/\-%]*\d)(?=[\d._~+/\-%]*[A-Za-z])[A-Za-z0-9._~+/\-%=]{8,})""", re.IGNORECASE)
# The headers a source of a layer carries: http-header:X-Api-Key=x (WMS, XYZ), http-header:Authorization='Bearer x'
# (WFS, ArcGIS), header.Authorization=x (/vsicurl)
_SOURCE_HEADER = re.compile(
    r"(?P<key>(?:http-header(?::|%3A)|header\.)[\w\-]*(?:key|token|authorization|secret|cookie)(?:=|%3D))"
    r"(?P<val>" + _QUOTED + r"""|[^\s&'"]+)""", re.IGNORECASE)
# Settings of GDAL and of the cloud libraries: AWS_SECRET_ACCESS_KEY=x, 'AZURE_STORAGE_SAS_TOKEN': 'x',
# --config GS_SECRET_ACCESS_KEY x. After ":" and unquoted, a value holds a digit: "KEY: not set" is a sentence
_SETTING = (r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:SECRET|SECRET_KEY|SECRET_ACCESS_KEY|ACCESS_KEY|ACCESS_KEY_ID|TOKEN"
            r"|SAS|API_KEY|CONNECTION_STRING|USERPWD|BEARER)")
_SETTING_VALUE = re.compile(
    r"(?P<key>(?:" + _SETTING + r"""(?:=["']?|["']?\s*:\s*["'])|--config[ \t]+""" + _SETTING + r"""[ \t]+["']?))"""
    + _NOTHING + r"""(?P<val>[^\s'"]+)""")
_SETTING_AFTER_COLON = re.compile(
    r"(?P<key>" + _SETTING + r"""["']?\s*:\s*)(?P<val>(?=[^\s'"]*\d)[^\s'"]{6,})""")
# Headers: Authorization: Bearer x (any scheme), X-Api-Key: x, and a long token after "Bearer" alone
_AUTHORIZATION_HEAD = r"""\bauthorization["']?\s*[:=]\s*["']?"""
_AUTHORIZATION = re.compile(
    r"(?P<key>" + _AUTHORIZATION_HEAD + r"(?:bearer|basic|token|apikey|oauth)\s+)" + _NOTHING + r"(?!(?:authentication|credentials)\b)"
    + r"""(?P<val>[^\s'"`,;)}\]]{6,})""", re.IGNORECASE)
# Digest and the signature of AWS hold several values: the rest of the header goes
_AUTHORIZATION_PARTS = re.compile(
    r"(?P<key>" + _AUTHORIZATION_HEAD + r"(?:digest|aws4-hmac-sha256)\s+)"
    r"""(?P<val>(?=[^\n\r']*=)[^\n\r']+)""", re.IGNORECASE)
# With no scheme, only a value that looks like a key: "Authorization: required" is a sentence
_AUTHORIZATION_KEY = re.compile(
    r"(?P<key>" + _AUTHORIZATION_HEAD + r""")(?P<val>(?=[^\s'"`,;)}\]]*\d)(?!aws4-)[^\s'"`,;)}\]]{8,})""", re.IGNORECASE)
_KEY_HEADER = re.compile(
    r"""(?P<key>(?<![\w\-])[\w\-]*(?:api-key|apikey|auth-token|security-token|subscription-key|private-token)"""
    r"""["']?\s*:\s*["']?)(?P<val>(?=[^\s'"`,;)}\]]*\d)[^\s'"`,;)}\]]{6,})""", re.IGNORECASE)
_BEARER = re.compile(
    r"(?P<key>\bbearer\s+)(?![\d\-]+T\d)(?![a-z]+(?:_[a-z0-9]+)+(?![\w\-]))"
    r"(?P<val>(?=[A-Za-z._~+/=\-]*\d)[A-Za-z0-9._~+/=\-]{16,})", re.IGNORECASE)
_SECRETS = (_SOURCE_HEADER, _URL_PARAMETER, _URL_SUFFIX_PARAMETER, _URL_LONG_PARAMETER, _BARE_PARAMETER,
            _QUOTED_PARAMETER, _BARE_SHORT_NAME, _SETTING_VALUE, _SETTING_AFTER_COLON, _AUTHORIZATION_PARTS,
            _AUTHORIZATION, _AUTHORIZATION_KEY, _KEY_HEADER, _BEARER)

# Cheap pre-check: most messages have nothing to mask
_HINT = re.compile(r'pass|pwd|://|token|key|sig|secret|credential|auth|bearer|session|jwt|code=|pair-id|_SAS|_STRING',
                   re.IGNORECASE)
_URI_HINT = re.compile(r'pass|pwd|://', re.IGNORECASE)


def _mask_value(match: 're.Match') -> str:
    value = match.group('val')
    head = match.group('key') + match.group('sep') if 'sep' in match.groupdict() else match.group('key')
    for opening, closing in (('"', '"'), ("'", "'"), ('%27', '%27'), ('&apos;', '&apos;'), ('&quot;', '&quot;'), ('{', '}')):
        if value.startswith(opening):
            return f"{head}{opening}{_MASK}{closing}"
    return f"{head}{_MASK}"


def _mask_urls(text: str) -> str:
    for pattern in (_URL_CREDENTIALS, _URL_CREDENTIALS_SLASH, _URL_CREDENTIALS_ENCODED):
        text = pattern.sub(rf'\1{_MASK}\3', text)
    return text


def mask_sensitive_text(text: Any) -> Any:
    """Replace the secrets found in a text (log line, error message) by ``***``.

    Handles ``key=value`` where the key ends in password / passwd / pwd (the
    PostgreSQL / QGIS ``password='x'`` form, ``PGPASSWORD=x``, ``user_password=x``,
    quoted or not, with escapes), dict / JSON renderings (``'password': 'x'``),
    ``scheme://user:x@host`` URLs, the keys and tokens of an address
    (``?token=x``, ``apikey=x``, ``&sig=x``), the headers that carry one
    (``Authorization: Bearer x``) and the settings of the cloud libraries
    (``AWS_SECRET_ACCESS_KEY=x``). The rest of the text is untouched, so a
    connection string stays useful for diagnostics. This one is meant for
    messages; use :func:`mask_uri_secrets` for data that is saved.

    Args:
        text: Any value; non-strings are returned as is.

    Returns:
        The text without secrets (the same object when there was none).
    """
    if not isinstance(text, str) or not _HINT.search(text):
        return text
    masked = _KEY_EQUALS.sub(_mask_value, text)
    masked = _QUOTED_KEY_COLON.sub(_mask_value, masked)
    masked = _PAIR.sub(_mask_value, masked)
    masked = _mask_urls(masked)
    for pattern in _SECRETS:
        masked = pattern.sub(_mask_value, masked)
    if _DATA_SOURCE.search(masked):
        masked = _SOURCE_PARAMETER.sub(_mask_value, masked)
    return masked


def mask_for_model(text: Any) -> Any:
    """What a message of Processing, of GDAL or of an error says to the model: no secret it recognises, and no home
    folder (it names the user of this computer). For messages: a whole answer of a tool is not passed here, the model
    needs the signed address of a resource it is to open.
    """
    return mask_home_dir(mask_sensitive_text(text))


def _home_folders() -> list:
    """The folders that name this machine's user: the home folder and its Windows variants."""
    import os
    candidates = [os.path.expanduser("~")]
    for variable in ("HOME", "USERPROFILE"):
        value = os.environ.get(variable, "")
        if value:
            candidates.append(value)
    drive, path = os.environ.get("HOMEDRIVE", ""), os.environ.get("HOMEPATH", "")
    if drive or path:
        candidates.append(drive + path)
    folders = sorted({os.path.normcase(os.path.abspath(value)) for value in candidates if value}, key=len,
                     reverse=True)
    return [folder for folder in folders if folder and folder not in (os.path.sep, "", ".")]


def _folder_pattern(folder: str, windows: bool) -> 're.Pattern':
    """``folder`` as texts write it: a path, a quoted string, a URL (``%20``) or JSON (``\\u00e9``).

    What follows must end its name: "/home/ana" is neither in "/home/anabel" nor in "/home/ana.old", but it is in
    "/home/ana'" and in "/home/ana: not found". On Windows, a separator is a "\\", a "/", or the "\\\\" of a
    ``repr``.
    """
    from json import dumps
    from urllib.parse import quote
    separator = r"[\\/]+" if windows else "/"
    names = ["|".join(sorted({re.escape(name), re.escape(quote(name)), re.escape(dumps(name)[1:-1])}))
             for name in re.split(separator, folder.rstrip("\\/"))]
    return re.compile(separator.join(f"(?:{name})" for name in names) + r"(?!\w|[.\-]\w)",
                      re.IGNORECASE if windows else 0)


def mask_home_dir(text: Any) -> Any:
    """Replace the home folder with ``~``: failure messages reach the model, usernames must not (audit of
    2026-11-24: the messages of a failed export sent the absolute path of the machine). Pure (unit tests)."""
    import os
    if not isinstance(text, str):
        return text
    for folder in _home_folders():
        if folder.strip("\\/"):
            text = _folder_pattern(folder, os.name == "nt").sub("~", text)
    return text


def mask_uri_secrets(text: Any) -> Any:
    """Replace the password of a connection string / URI found in a text by ``***``.

    Narrower than :func:`mask_sensitive_text`, for data that is saved
    (config.json, project settings): only ``password=`` / ``sslpassword=`` in
    the URI form and ``scheme://user:x@host`` URLs. An expression that merely
    mentions a column called ``passwd`` is not altered.

    Args:
        text: Any value; non-strings are returned as is.

    Returns:
        The text without the password (the same object when there was none).
    """
    if not isinstance(text, str) or not _URI_HINT.search(text):
        return text
    return _mask_urls(_URI_PASSWORD.sub(_mask_value, text))


def scrub_secrets_in_place(data: Any) -> int:
    """Mask the connection passwords saved by an older version, in a JSON-like structure.

    Walks dicts and lists and applies :func:`mask_uri_secrets` to every string;
    an ``ACTIVE_POSTGRESQL`` entry (a connection at run time, never to be saved)
    that holds anything is emptied. Never logs a value.

    Args:
        data: Parsed config.json / project settings, modified in place.

    Returns:
        int: Number of values corrected (0 when there was nothing to mask).
    """
    corrections = 0

    def walk(node):
        nonlocal corrections
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for key, value in list(items):
            if isinstance(node, dict) and key == 'ACTIVE_POSTGRESQL' and value not in (None, '', [], {}):
                node[key] = ''
                corrections += 1
            elif isinstance(value, str):
                masked = mask_uri_secrets(value)
                if masked != value:
                    node[key] = masked
                    corrections += 1
            elif isinstance(value, (dict, list)):
                walk(value)

    if isinstance(data, (dict, list)):
        walk(data)
    return corrections


class SecretMaskingFilter(logging.Filter):
    """Handler filter that masks passwords in the message and the traceback.

    It never rejects a record and never raises: a record that cannot be
    formatted is left for ``logging`` to report as usual.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            masked = mask_sensitive_text(message)
            if masked is not message and masked != message:
                record.msg = masked
                record.args = None
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = mask_sensitive_text(record.exc_text)
        except Exception:  # nosec B110 - logging must never fail because of the masking
            pass
        return True


def install_secret_masking(handler: logging.Handler) -> logging.Handler:
    """Attach a :class:`SecretMaskingFilter` to a handler (once).

    Args:
        handler: Any logging handler.

    Returns:
        The same handler, for chaining.
    """
    if not any(isinstance(f, SecretMaskingFilter) for f in handler.filters):
        handler.addFilter(SecretMaskingFilter())
    return handler
