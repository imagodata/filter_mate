"""A user can review a source proposal without it being tested, added or enabled automatically."""
from unittest.mock import MagicMock

import pytest

from .test_agent_model_tab import _APP, _dialog, panel_module  # noqa: F401 - keep the Qt application alive

pytestmark = pytest.mark.unit


def test_pasted_capabilities_url_detects_kind_and_normalizes_only_when_the_user_adds():
    dialog = _dialog()
    tester = dialog._tester = MagicMock(return_value='It answers.')
    dialog.new_address.setText('https://geo.example.org/ows?SERVICE=WFS&REQUEST=GetCapabilities')
    dialog.new_name.setText('Water data')
    assert dialog.new_kind.currentData() == 'wfs' and not dialog._custom
    dialog.add_button.click()
    source = dialog._custom[0]
    assert source.address == 'https://geo.example.org/ows' and source.title == 'Water data'
    assert source.id in dialog.chosen_sources() and dialog._selected_source() == source
    tester.assert_not_called()
    dialog.test_button.click()
    tester.assert_called_once_with(source)
    dialog.close()


def test_an_agent_draft_is_reviewable_without_adding_or_enabling_anything():
    dialog = _dialog()
    before = dialog.chosen_custom_sources(), dialog.chosen_sources()
    dialog.prefill_source({'address': 'https://geo.example.org/wfs', 'kind': 'wfs', 'title': 'Hydrology'})
    assert (dialog.chosen_custom_sources(), dialog.chosen_sources()) == before
    assert dialog.new_name.text() == 'Hydrology' and not dialog.new_enabled.isChecked()
    assert 'Unverified' in dialog.source_result.text()
    dialog.add_button.click()
    assert len(dialog._custom) == 1 and dialog._custom[0].id not in dialog.chosen_sources()
    dialog.close()


def test_unknown_site_requires_a_service_type_and_duplicate_add_does_not_duplicate_sources():
    dialog = _dialog()
    dialog.new_address.setText('https://example.org/catalogue')
    assert not dialog.new_kind.currentData()
    dialog.add_button.click()
    assert not dialog._custom and 'Choose the service type' in dialog.source_result.text()
    for _ in range(2):
        dialog.new_address.setText('https://example.org/wfs')
        dialog.add_button.click()
    assert len(dialog._custom) == 1
    dialog.close()


def test_manual_kind_choice_is_not_replaced_while_editing_the_address():
    dialog = _dialog()
    dialog.new_kind.setCurrentIndex(dialog.new_kind.findData('wms'))
    dialog.new_kind.activated.emit(dialog.new_kind.currentIndex())
    dialog.new_address.setText('https://example.org/wfs')
    assert dialog.new_kind.currentData() == 'wms'
    dialog.close()


def _source_row(dialog, identifier):
    root = dialog.sources_tree.invisibleRootItem()
    return next(root.child(i).child(j) for i in range(root.childCount()) for j in range(root.child(i).childCount())
                if root.child(i).child(j).data(0, panel_module._TURN_ROLE) == identifier)


def _bulk_actions(dialog, item):
    menu = dialog._sources_context_menu(item)
    return menu, [action for action in menu.actions() if action.text() in ('Select all', 'Deselect all',
                                                                 'Select all visible', 'Deselect all visible')]


def test_source_category_can_be_checked_and_unchecked_from_header_or_child_without_saving():
    dialog = _dialog(enabled_sources=('ign_wfs',))
    basemap = _source_row(dialog, 'osm_tiles')
    group = basemap.parent()
    menu, actions = _bulk_actions(dialog, group)
    assert menu.actions()[0].text() == group.text(0)
    assert not menu.actions()[0].isSeparator() and not menu.actions()[0].isEnabled()
    assert actions[0].isEnabled() and not actions[1].isEnabled()
    actions[0].trigger()
    expected = {'ign_wfs'} | {group.child(i).data(0, panel_module._TURN_ROLE) for i in range(group.childCount())}
    assert set(dialog.chosen_sources()) == expected
    menu.deleteLater()
    menu, actions = _bulk_actions(dialog, basemap)
    assert not actions[0].isEnabled() and actions[1].isEnabled()
    actions[1].trigger()
    assert dialog.chosen_sources() == ('ign_wfs',)
    dialog.reject()


def test_bulk_checking_respects_search_and_keeps_hidden_checked_sources():
    dialog = _dialog(enabled_sources=('ign_wfs',))
    dialog.sources_search.setText('OpenStreetMap')
    menu, actions = _bulk_actions(dialog, _source_row(dialog, 'osm_tiles').parent())
    assert actions[0].text() == 'Select all visible'
    actions[0].trigger()
    assert 'osm_tiles' in dialog.chosen_sources() and 'ign_wfs' in dialog.chosen_sources()
    menu.deleteLater()  # opened again, as by hand: the action built disabled stays so under Qt 6
    menu, actions = _bulk_actions(dialog, _source_row(dialog, 'osm_tiles').parent())
    actions[1].trigger()
    assert dialog.chosen_sources() == ('ign_wfs',)
    menu.deleteLater()
    dialog.close()


def test_clicking_a_source_can_check_its_protocol_without_checking_other_types():
    dialog = _dialog()
    menu, actions = _bulk_actions(dialog, _source_row(dialog, 'ign_wfs'))
    assert len(actions) == 4  # its category, then its exact WFS type
    actions[2].trigger()
    sources = {source.id: source for source in dialog._listed()}
    assert set(dialog.chosen_sources()) == {key for key, source in sources.items() if source.kind == 'wfs'}
    menu.deleteLater()
    dialog.close()
