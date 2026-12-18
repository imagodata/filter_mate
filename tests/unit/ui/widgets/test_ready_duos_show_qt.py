# -*- coding: utf-8 -*-
"""What opens once « + » or the card of the agent made panels (ui/controllers/ready_duos.py, ``show_made``): the duo by
its upper panel, the two panels made apart each in its half, the single one. The dock is a stand-in; the whole way is
tests/qgis_headless/check_ready_duos.py."""
import importlib
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import PKG, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
PAIR = [dict(id="m2", place="bottom"), dict(id="m3", place="top"), dict(id="m4", place="bottom"),
        dict(id="m5", place="top")]


@pytest.fixture
def scene(real_qt):  # noqa: F811
    module = importlib.import_module(PKG + ".ui.controllers.ready_duos")
    said, view = [], SimpleNamespace(on=True, unchained=False)

    def set_apart(apart):
        said.append(("apart", apart))
        view.unchained = apart
    view.set_apart = set_apart
    sections = SimpleNamespace(open_section=lambda key: said.append(("open", key)))
    panels = SimpleNamespace(_dock=SimpleNamespace(_fm_sections=sections), _view=view,
                             section_opened=lambda key: said.append(("opened", key)))
    return SimpleNamespace(show=module.show_made, forms=module.ready_duos, panels=panels, view=view, said=said)


def test_a_duo_opens_by_its_upper_panel(scene):
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO)
    assert scene.said == [("open", "module_m3"), ("opened", "module_m3")]


def test_a_duo_made_after_panels_made_apart_closes_the_chain(scene):
    """Reviewed on 2026-12-18: the chain left open (it is kept from one session to the next), the upper panel of the
    duo opened without the lower one, and the two did not filter together."""
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.APART)
    assert scene.said == [("apart", True), ("open", "module_m2"), ("opened", "module_m2"), ("open", "module_m3"),
                          ("opened", "module_m3")]
    del scene.said[:]
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.DUO)
    assert scene.said == [("apart", False), ("open", "module_m3"), ("opened", "module_m3")]


def test_a_single_panel_leaves_the_chain_as_it_is(scene):
    scene.view.unchained = True
    scene.show(scene.panels, [dict(id="m2", place="bottom")], ["m2"], scene.forms.SINGLE)
    assert scene.said == [("open", "module_m2"), ("opened", "module_m2")]


def test_the_classic_dock_has_no_chain_to_open(scene):
    scene.view.on = False
    scene.show(scene.panels, PAIR, ["m3", "m5"], scene.forms.APART)
    assert ("apart", True) not in scene.said and ("open", "module_m3") in scene.said
