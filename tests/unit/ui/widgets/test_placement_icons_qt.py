# -*- coding: utf-8 -*-
"""The drawn thumbnails of where a panel opens (ui/widgets/placement_icons.py): in « Placement ▸ » of a panel and on the
forms of the page « + » (lot 3 of the proposal of 21/12/2026). The menu is tests/unit/ui/widgets/test_panel_duos_qt.py;
the page in a real QGIS, tests/qgis_headless/check_ready_duos.py."""
import importlib

import pytest

from .test_module_tab_qt import PKG, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit


@pytest.fixture
def icons(real_qt):  # noqa: F811
    return importlib.import_module(PKG + ".ui.widgets.placement_icons")


def test_each_placement_has_its_own_drawing_in_the_colours_of_the_dock(icons):
    drawn = {}
    for key in icons.KEYS:
        for dark in (False, True):
            picture = icons.pixmap(key, dark)
            assert not picture.isNull() and picture.devicePixelRatio() == icons.RATIO
            assert (picture.width() / icons.RATIO, picture.height() / icons.RATIO) == (icons.WIDTH, icons.HEIGHT)
            drawn[key, dark] = picture.toImage()
    for key in icons.KEYS:
        assert drawn[key, False] != drawn[key, True], f"{key}: the same in the dark dock"
        assert all(drawn[key, False] != drawn[other, False] for other in icons.KEYS if other != key), key
    assert not icons.icon(icons.KEYS[0]).isNull()
    with pytest.raises(KeyError):
        icons.pixmap("nowhere")


def test_each_layout_of_the_panel_has_its_own_drawing_too(icons):
    """Classic, Hybrid, Separate panels (ui/widgets/layout_icons.py): in « Layout ▸ » of the row of tabs and on the card
    of the setup."""
    layouts = importlib.import_module(PKG + ".ui.widgets.layout_icons")
    presets = importlib.import_module(PKG + ".core.domain.layout_presets")
    assert layouts.KEYS == presets.PRESETS
    drawn = {(key, dark): layouts.pixmap(key, dark).toImage() for key in layouts.KEYS for dark in (False, True)}
    for key in layouts.KEYS:
        assert drawn[key, False] != drawn[key, True], f"{key}: the same in the dark dock"
        assert all(drawn[key, False] != drawn[other, False] for other in layouts.KEYS if other != key), key
        assert drawn[key, False].size() == icons.pixmap(icons.KEYS[0]).toImage().size()
    with pytest.raises(KeyError):
        layouts.pixmap(presets.CUSTOM)


def test_every_form_of_the_page_is_drawn_as_the_placement_it_makes(icons):
    ready = importlib.import_module(PKG + ".core.modules.ready_duos")
    roles = importlib.import_module(PKG + ".core.modules.roles")
    assert set(icons.FORMS) == set(ready.FORMS)
    assert icons.FORMS[ready.SINGLE] == roles.ALONE and icons.FORMS[ready.ABOVE] == roles.ABOVE
    assert icons.FORMS[ready.DASHBOARD] == roles.WINDOW  # the picture of « Placement ▸ Dashboard »
    assert set(icons.FORMS.values()) - {icons.APART} <= set(roles.PLACEMENTS)


def test_the_forms_of_the_page_carry_their_thumbnails(icons):
    page_module = importlib.import_module(PKG + ".ui.widgets.ready_duos_page")
    controller = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    host = QtWidgets.QWidget()
    row = QtWidgets.QWidget(host)
    page = page_module.ReadyDuosPage(host, row)
    try:
        page.set_forms(controller.forms())
        assert len(page.forms) == 5
        for radio in page.forms:
            assert not radio.icon().isNull(), radio.property("fm_form")
            assert radio.iconSize() == icons.SIZE
        before = page.forms[0].icon().cacheKey()
        page._restyle()  # the theme of the dock again: drawn again, in its colours
        assert page.forms[0].icon().cacheKey() != before
    finally:
        host.deleteLater()
