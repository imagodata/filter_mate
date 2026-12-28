"""The page the dialog of what is new opens (filter_mate.py, ``_show_whats_new``, extracted with ast): the upgrade page
of the site for who comes from a version before 5.2, the guide for who already had it."""
import ast
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "filter_mate.py"
_SITE = "https://www.filtermate.cloud/"


class _Button:
    made = []

    def __init__(self, label):
        self.label, self.clicked = label, MagicMock()
        _Button.made.append(self)

    def setDefault(self, value):  # noqa: N802 - Qt name
        pass


_LABELS = ("Open the user guide", "See what changed in 5.2")  # the button of the page, never both


def _opened(monkeypatch, seen, locale, shipped=None):
    """The address the button of the guide opens for a profile that saw ``seen``; ``shipped`` replaces the version of
    the dialog (a later release than the one that brought the upgrade page)."""
    tree = ast.parse(_PLUGIN.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FilterMate")
    constants = {n.targets[0].id: ast.literal_eval(n.value) for n in cls.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") in ("WHATS_NEW_VERSION", "UPGRADE_SERIES", "UPGRADE_SEEN")}
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_show_whats_new")
    for name in ("fm_pkg", "fm_pkg.ui", "fm_pkg.ui.controllers"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        sys.modules[name].__path__ = []
    monkeypatch.setitem(sys.modules, "fm_pkg.ui.controllers.welcome_tour",
                        types.SimpleNamespace(whats_new=lambda **_: ""))
    values = {} if seen is None else {"FilterMate/whats_new_seen": seen}
    urls = []
    _Button.made = []
    namespace = {"__name__": "fm_pkg.filter_mate", "__package__": "fm_pkg",
                 "QSettings": lambda: types.SimpleNamespace(value=values.get, setValue=values.__setitem__),
                 "QDialog": MagicMock(), "QVBoxLayout": MagicMock(), "QHBoxLayout": MagicMock(), "QLabel": MagicMock(),
                 "QPushButton": _Button, "QUrl": str,
                 "QDesktopServices": types.SimpleNamespace(openUrl=urls.append)}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_PLUGIN), "exec"), namespace)
    plugin = types.SimpleNamespace(iface=MagicMock(), app=None, tr=lambda text: text, _current_locale=locale,
                                   _agent_section_on=lambda: False, **constants)
    if shipped:
        plugin.WHATS_NEW_VERSION = shipped
    assert namespace["_show_whats_new"](plugin) is True
    button = next(b for b in _Button.made if b.label in _LABELS)
    button.clicked.connect.call_args[0][0]()
    _opened.label = button.label
    return urls[0]


@pytest.mark.unit
@pytest.mark.parametrize("locale, suffix", [("en", ".html"), ("fr", ".fr.html"), ("de", ".html")])
@pytest.mark.parametrize("seen", [None, 6])  # 5.1.4 kept 6; a version before the dialog kept nothing
def test_who_comes_from_before_5_2_opens_the_upgrade_page(monkeypatch, seen, locale, suffix):
    assert _opened(monkeypatch, seen, locale) == f"{_SITE}upgrade-5.2{suffix}"


@pytest.mark.unit
@pytest.mark.parametrize("locale, suffix", [("en", ".html"), ("fr", ".fr.html")])
def test_who_already_had_5_2_keeps_the_guide(monkeypatch, locale, suffix):
    assert _opened(monkeypatch, 7, locale, shipped=8) == f"{_SITE}guide{suffix}#interface"
    assert _opened(monkeypatch, 6, locale, shipped=8) == f"{_SITE}upgrade-5.2{suffix}"


@pytest.mark.unit
def test_the_button_says_the_page_it_opens(monkeypatch):
    """It said "Open the user guide" for the upgrade page too (28/12/2026)."""
    assert _opened(monkeypatch, 6, "en").endswith("upgrade-5.2.html")
    assert _opened.label == "See what changed in 5.2"
    assert _opened(monkeypatch, 7, "en", shipped=8).endswith("guide.html#interface")
    assert _opened.label == "Open the user guide"
