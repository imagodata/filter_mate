# -*- coding: utf-8 -*-
"""filtermate_core.digest.md5: the MD5 of a name or of a cache key, on every Python of QGIS (3.8 to 3.13)."""
import hashlib
import sys

import pytest

from filtermate_core import digest

pytestmark = pytest.mark.unit


def _python_38(data=b''):
    return hashlib.new('md5', data)


def test_the_digest_is_the_one_of_hashlib():
    assert digest.md5(b'fm_temp').hexdigest() == hashlib.new('md5', b'fm_temp').hexdigest()
    assert digest.md5().hexdigest() == hashlib.new('md5').hexdigest()


def test_python_38_is_not_given_the_keyword_it_does_not_know(monkeypatch):
    """2026-12-27: ``md5(..., usedforsecurity=False)`` raised TypeError there, and FilterMate did not start."""
    monkeypatch.setattr(digest.hashlib, 'md5', _python_38)
    monkeypatch.setattr(digest.sys, 'version_info', (3, 8, 20))
    assert digest.md5(b'x').hexdigest() == hashlib.new('md5', b'x').hexdigest()


@pytest.mark.skipif(sys.version_info < (3, 9), reason="the keyword is of Python 3.9")
def test_the_others_say_it_is_not_for_security(monkeypatch):
    asked = []
    monkeypatch.setattr(digest.hashlib, 'md5', lambda data=b'', **options: asked.append(options))
    digest.md5(b'x')
    assert asked == [{'usedforsecurity': False}]
