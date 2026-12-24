"""Slash commands are explicit first-word requests, not paths, links or arbitrary tool dispatch."""
import pytest

from core.agent.skill_commands import completion_prefix, matching, requested_skill

pytestmark = pytest.mark.unit


@pytest.mark.parametrize('text,name', [('/brainstorm', 'brainstorm'), (' /Designer propose two maps', 'designer'),
                                     ('/datasets\nFind buildings', 'datasets'), ('/connector-data query', 'connector-data')])
def test_skill_command_at_the_start(text, name):
    assert requested_skill(text) == name


@pytest.mark.parametrize('text', ['/tmp/map.geojson', '/tmp/map', 'Use /designer for this',
                                 'https://host/designer', '/designer.svg', 'C:/data/map', '/../../etc', '//server/share'])
def test_paths_and_mentions_in_prose_are_not_commands(text):
    assert requested_skill(text) is None


def test_completion_only_in_the_first_command_word():
    assert completion_prefix('/') == ''
    assert completion_prefix(' /Bra') == 'bra'
    assert completion_prefix('/brainstorm compare') is None
    assert completion_prefix('use /bra') is None
    assert completion_prefix('/tmp/data') is None


def test_a_title_is_searched_with_its_accents():
    assert completion_prefix('/Équi') == 'équi'
    rows = [('/designer — Coordonner les styles', 'designer'), ('/styles — Composer un style fini', 'styles'),
            ('/asset-maintenance — Équipements et maintenance', 'asset-maintenance')]
    assert [row[1] for row in matching('equi', rows)] == [row[1] for row in matching('équi', rows)] == ['asset-maintenance']


def test_a_name_comes_before_a_title_and_a_word_is_found_by_its_start_alone():
    rows = [('/designer — Coordonner les styles', 'designer'), ('/styles — Composer un style fini', 'styles'),
            ('/panel-widgets — Widgets pour images', 'panel-widgets')]
    assert [row[1] for row in matching('styles', rows)] == ['styles', 'designer']
    assert [row[1] for row in matching('widg', rows)] == ['panel-widgets']  # the second word of a name
    assert matching('yles', rows) == [] and matching('zzz', rows) == []
    assert matching('', rows) == rows


def test_a_title_is_searched_in_every_script_and_with_an_apostrophe():
    """Second review of the lot: the list closed at the second sign typed in Hindi and in Thai, and in Chinese only the
    first word of a title was found."""
    rows = [('/open-data — डेटा खोजें और लाएँ', 'hi'), ('/styles — ค้นหาข้อมูล', 'th'), ('/layouts — 在项目中查找数据', 'zh'),
            ('/telecom — Le réseau d’électricité', 'fr')]
    for typed, found in (('खोजे', 'hi'), ('ข้อมูล', 'th'), ('数据', 'zh'), ("d'é", 'fr'), ('d’e', 'fr'), ('elec', 'fr')):
        assert completion_prefix('/' + typed) == typed
        assert [row[1] for row in matching(typed, rows)] == [found], typed


def test_the_sentence_every_skill_of_the_user_has_is_not_searched():
    rows = [('/mine — Custom skill; review and permissions still apply', 'mine'), ('/styles — Custom styles', 'styles'),
            ('/customs-zones — Custom skill; review and permissions still apply', 'customs-zones')]
    titled = {'styles'}.__contains__
    assert [row[1] for row in matching('custom', rows, titled)] == ['customs-zones', 'styles']
    assert [row[1] for row in matching('zone', rows, titled)] == ['customs-zones']  # its name is
