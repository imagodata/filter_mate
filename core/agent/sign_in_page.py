# -*- coding: utf-8 -*-
"""The page the browser shows when a sign-in to FilterMate Cloud comes back to this computer (plain Python).

One small page that holds all it shows: no font, picture or script from anywhere, and the browser is told to load none
(``Content-Security-Policy``). Its words come translated from adapters/agent/cloud_account.py, which answers once it
knows how the sign-in ended.
"""
from __future__ import annotations

import base64
import hashlib
from html import escape
import re
from typing import Sequence

_STYLE = """
:root{color-scheme:light dark;--page:#f3f3f3;--card:#fff;--line:#d9d9d9;--text:#1f1f1f;--muted:#5f5f5f;--mark:#c62828}
.done,.waiting{--mark:#2f6db5}
@media(prefers-color-scheme:dark){
:root{--page:#1c1c1c;--card:#242424;--line:#343434;--text:#e8e8e8;--muted:#a9a9a9;--mark:#e57373}
.done,.waiting{--mark:#8fc3f5}}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--page);color:var(--text);
font:16px/1.5 system-ui,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
main{box-sizing:border-box;width:min(27rem,calc(100vw - 2rem));margin:1rem;padding:2rem;background:var(--card);
border:1px solid var(--line);border-radius:12px;text-align:center}
svg{width:48px;height:48px;fill:none;stroke:var(--mark);stroke-width:3;stroke-linecap:round;stroke-linejoin:round}
h1{margin:.75rem 0 .5rem;font-size:1.35rem;line-height:1.3}
p{margin:.5rem 0 0;overflow-wrap:anywhere}
.name{margin-top:1.5rem;color:var(--muted);font-size:.85rem}
"""
# How the sign-in stands: done, to finish in QGIS, or over without a session
_MARKS = {'done': 'M15 25l6 6 12-13', 'waiting': 'M14 24h20M26 16l8 8-8 8', 'stopped': 'M24 14v13M24 34v.1'}
_POLICY = ("default-src 'none'; style-src 'sha256-"
           + base64.b64encode(hashlib.sha256(_STYLE.encode('utf-8')).digest()).decode('ascii')
           + "'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def answer(title: str, texts: Sequence[str], mark: str = 'stopped', language: str = '', status: str = '200 OK') -> bytes:
    """The whole HTTP answer: the page that says ``title``, then ``texts``, one paragraph each, as plain text in
    ``language`` (« fr », « pt_BR »), with the mark of a sign-in that is ``done``, ``waiting`` for QGIS or ``stopped``."""
    language = language.replace('_', '-')
    if not re.fullmatch(r'[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*', language):
        language = 'en'
    # The empty icon keeps the browser from asking for /favicon.ico, on a port that is closed by then.
    paragraphs = ''.join(f'<p dir="auto">{escape(text)}</p>' for text in texts)
    page = (f'<!DOCTYPE html>\n<html lang="{language}"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">'
            f'<style>{_STYLE}</style></head>\n<body><main class="{mark}">'
            f'<svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="21"/><path d="{_MARKS[mark]}"/></svg>'
            f'<h1 dir="auto">{escape(title)}</h1>{paragraphs}<p class="name">FilterMate</p>'
            '</main></body></html>\n').encode('utf-8')
    head = (f'HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(page)}\r\n'
            f'Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\n'
            f'Content-Security-Policy: {_POLICY}\r\nConnection: close\r\n\r\n')
    return head.encode('ascii') + page
