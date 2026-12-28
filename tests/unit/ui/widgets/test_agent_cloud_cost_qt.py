"""The cost of the last request and the units left, on the real panel: read after the answer, never held against it."""
import importlib
import sys
import types
from types import SimpleNamespace
from unittest import mock

import pytest

from .test_agent_panel_ux_qt import (_ROOT, QtCore, QtGui, QtWidgets, _ready_panel, isolated_settings, panel_module,  # noqa: F401 - fixtures
                                     panels_deleted, real_qt_icons)

pytestmark = pytest.mark.unit
ROOT = panel_module.__package__.rsplit('.ui.', 1)[0]


def _controller():
    """The module alone, on the Qt of the panel: the package of the controllers is not needed."""
    package = types.ModuleType(ROOT + '.ui.controllers')
    package.__path__ = [str(_ROOT / 'ui' / 'controllers')]
    with mock.patch.dict(sys.modules, {'qgis.PyQt': types.ModuleType('qgis.PyQt'), 'qgis.PyQt.QtCore': QtCore,
                                       package.__name__: package}):
        return importlib.import_module(ROOT + '.ui.controllers.agent_cloud_cost')


cost = _controller()
gauge = importlib.import_module(panel_module.__package__ + '.agent_units_gauge')  # the one of that panel
usage_module = importlib.import_module(ROOT + '.core.agent.cloud_usage')
CLOUD = SimpleNamespace(target='https://filtermate.cloud')


@pytest.fixture
def panel():
    return _ready_panel()


@pytest.fixture(autouse=True)
def numbers_in_english():
    before = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale('en_US'))
    yield
    QtCore.QLocale.setDefault(before)


def usage(left=412, charged=13_000, state='settled', confirmed=True, held=0, request='r1'):
    return {'limit_micro_usd': 15_000_000, 'remaining_micro_usd': left * 10_000, 'requests': [
        {'id': request, 'state': state, 'charged_amount': charged, 'reserved_amount': held, 'usage_confirmed': confirmed}]}


class Service:
    """Answers what the test gives, when it says so."""

    def __init__(self, panel):
        self.asked, self.waits, self.stopped = [], [], 0
        self.costs = cost.CloudCost(panel, read=self.read, later=lambda delay, step: self.waits.append((delay, step)))

    def read(self, _values, done):
        self.asked.append(done)
        return lambda: setattr(self, 'stopped', self.stopped + 1)

    def answer(self, value):
        self.waits.pop(0)[1]()
        self.asked.pop(0)(value)


def test_the_cost_comes_after_the_time_and_the_tokens_stay_in_the_tooltip(panel):
    service = Service(panel)
    panel.set_status('Took 12 s', tooltip='This request: 8 400 tokens read')
    service.costs.ended(CLOUD, 'r1', 'Took 12 s', '8 400 tokens')
    assert panel.status.text() == 'Took 12 s' and not panel.units_gauge.isVisibleTo(panel)
    service.answer(usage())
    assert panel.status.text() == 'Took 12 s · 1.3 units' and '8 400' in panel.status.toolTip()
    assert panel.units_gauge.isVisibleTo(panel) and panel.units_gauge.label.text() == '412 left of 1,500'
    said = panel.units_gauge.accessibleDescription()
    assert 'Last request: 1.3 units' in said and 'at least 70%' in said
    assert not service.waits  # settled: nothing more is asked


@pytest.mark.parametrize('answer', [None, {'calls': []}, {'limit_micro_usd': 0, 'requests': []}])
def test_a_service_that_does_not_say_leaves_the_line_of_today(panel, answer):
    service = Service(panel)
    panel.set_status('Took 12 s')
    service.costs.ended(CLOUD, 'r1', 'Took 12 s', '8 400 tokens')
    service.answer(answer)
    assert panel.status.text() == 'Took 12 s · 8 400 tokens' and not panel.units_gauge.isVisibleTo(panel)


def test_a_request_still_counted_is_read_again_then_no_more(panel):
    service = Service(panel)
    panel.set_status('Took 2 s')
    service.costs.ended(CLOUD, 'r1', 'Took 2 s', '')
    assert service.waits[0][0] == cost.DELAYS[0]
    service.answer(usage(state='pending', charged=0, held=30_000, confirmed=False))
    assert panel.status.text() == 'Took 2 s' and panel.units_gauge.isVisibleTo(panel)  # what is held is no cost
    service.answer(usage(charged=8000))
    assert panel.status.text() == 'Took 2 s · 0.80 units' and not service.waits


@pytest.mark.parametrize('last', [None, 'pending'])
def test_a_cost_that_never_comes_leaves_the_tokens(panel, last):
    service = Service(panel)
    panel.set_status('Took 2 s')
    service.costs.ended(CLOUD, 'r1', 'Took 2 s', '8 400 tokens')
    for _delay in cost.DELAYS[:-1]:
        service.answer(usage(state='pending'))
        assert panel.status.text() == 'Took 2 s'
    service.answer(last and usage(state=last))
    assert panel.status.text() == 'Took 2 s · 8 400 tokens' and not service.waits


@pytest.mark.parametrize('broken', ['answer', 'ask'])
def test_an_answer_out_of_reason_or_a_reading_that_fails_never_leaves_the_event(panel, broken):
    service = Service(panel)
    panel.set_status('Took 2 s')
    if broken == 'ask':
        service.costs._ask = lambda _values, _done: 1 / 0
    service.costs.ended(CLOUD, 'r1', 'Took 2 s', '8 400 tokens')
    if broken == 'ask':
        service.waits.pop(0)[1]()
    else:
        service.answer(dict(usage(charged=10 ** 400), limit_micro_usd=10 ** 400))
    assert panel.status.text() == 'Took 2 s · 8 400 tokens' and not service.waits


def test_nothing_is_read_once_closed(panel):
    service = Service(panel)
    service.costs.close()
    service.costs.ended(CLOUD, 'r1', 'Took 2 s')
    assert not service.waits


def test_the_line_of_another_request_is_never_written_over(panel):
    service = Service(panel)
    panel.set_status('Took 12 s')
    service.costs.ended(CLOUD, 'r1', 'Took 12 s', '8 400 tokens')
    panel.set_status('Thinking…')
    service.answer(usage())
    assert panel.status.text() == 'Thinking…' and panel.units_gauge.isVisibleTo(panel)


def test_a_stop_tells_the_units_left_and_keeps_its_words(panel):
    service = Service(panel)
    panel.set_status('Stopped.')
    service.costs.ended(CLOUD, 'r1')
    service.answer(usage(confirmed=False))
    assert panel.status.text() == 'Stopped.'
    assert 'Last request: ≈ 1.3 units · Estimated' in panel.units_gauge.accessibleDescription()


def test_only_the_last_request_is_read_and_a_stop_forgets_it(panel):
    service = Service(panel)
    service.costs.ended(CLOUD, 'r1', 'Took 1 s')
    service.waits.pop(0)[1]()
    late = service.asked.pop(0)
    service.costs.ended(CLOUD, 'r2', 'Took 1 s')
    assert service.stopped == 1
    late(usage(left=7))
    assert not panel.units_gauge.isVisibleTo(panel)
    service.costs.stop()
    service.waits.pop(0)[1]()
    assert not service.asked  # nothing leaves once stopped


def test_a_request_without_a_name_reads_nothing(panel):
    service = Service(panel)
    service.costs.ended(CLOUD, '', 'Took 1 s')
    assert not service.waits


def test_a_number_below_two_is_singular_in_french_only(monkeypatch):
    seen = []
    monkeypatch.setattr(gauge, '_tr', lambda text: seen.append(text) or text)
    for units, language in ((1.3, 'fr_FR'), (1.96, 'fr'), (0, 'fr'), (1.3, 'en'), (1.3, 'de'), (1, 'en'), (0, 'en')):
        gauge.cost_words(usage_module.RequestCost(units, True, True), language)
    assert seen == ['{} unit', '{} units', '{} unit', '{} units', '{} units', '{} unit', '{} units']  # 1.96 reads « 2 »


def test_a_very_small_cost_is_not_said_free():
    assert gauge.number(0.004) == '< 0.01' and gauge.number(0) == '0' and gauge.number(1234.6) == '1,235'
    assert [gauge.number(value) for value in (0.8, 0.996, 1.96, 9.96, 10.4)] == ['0.80', '1', '2', '10', '10']


def test_what_is_left_is_rounded_down_so_that_a_small_request_shows(panel):
    said = {1500: '1,500', 1499.8022: '1,499', 100: '100', 99.8022: '99.8', 99.97: '99.9', 50.04: '50', 9.96: '9.9',
            1.1: '1.1', 0.996: '0.99', 0.29: '0.29', 0.004: '< 0.01', 0: '0', -1: '0'}
    assert {value: gauge.number_left(value) for value in said} == said
    # Every amount the service can say of a small quota: never more than there is, never a step too low.
    for micro_usd in range(100, 1_000_001, 100):
        value = micro_usd / usage_module.MICRO_USD_PER_UNIT
        step = 0.01 if value < 1 else 0.1 if value < 100 else 1
        assert -1e-9 <= value - float(gauge.number_left(value)) < step - 1e-9, value
    panel.set_units(usage_module.Balance(100, 99.8022), usage_module.RequestCost(0.1978, True, True))
    assert panel.units_gauge.label.text() == '99.8 left of 100'
    assert 'Last request: 0.20 units' in panel.units_gauge.accessibleDescription()


def test_units_kept_from_an_earlier_reading_say_when_it_was(panel):
    """The gauge at the opening of QGIS: what the service last said, nothing is asked."""
    panel.set_units(usage_module.Balance(25, 24.3), read_at=1_800_000_000)
    when = QtCore.QLocale().toString(QtCore.QDateTime.fromSecsSinceEpoch(1_800_000_000), QtCore.QLocale.FormatType.ShortFormat)
    said = panel.units_gauge.accessibleDescription()
    assert panel.units_gauge.isVisibleTo(panel) and panel.units_gauge.label.text() == '24.3 left of 25'
    assert when and f'Last reading: {when}' in said and 'Last request' not in said
    panel.set_units(usage_module.Balance(25, 24.1), usage_module.RequestCost(0.2, True, True))  # read just now
    said = panel.units_gauge.accessibleDescription()
    assert 'Last reading' not in said and 'Last request: 0.20 units' in said


def test_the_gauge_warns_and_makes_room_in_a_narrow_dock(panel):
    colors = []
    for left in (1200, 400, 100, 0):
        panel.set_units(usage_module.Balance(1500, left))
        colors.append(panel.units_gauge.bar.fill.name())
    assert len(set(colors[:3])) == 3 and colors[2] == colors[3]
    assert 'exhausted' in panel.units_gauge.accessibleDescription()
    drawn = panel.units_gauge.bar.grab().toImage()
    middle, danger = drawn.pixelColor(drawn.width() // 2, 0), panel.units_gauge.bar.fill
    assert middle.red() > middle.green() + 40 and danger.red() > danger.green()  # nothing left is not a grey bar
    panel.units_gauge.set_compact(True)
    assert not panel.units_gauge.label.isVisibleTo(panel.units_gauge) and panel.units_gauge.bar.isVisibleTo(panel)
    panel.set_units(None)
    assert not panel.units_gauge.isVisibleTo(panel)


def test_a_renewal_that_waits_for_its_payment_is_not_a_quota_used_up(panel):
    panel.set_units(usage_module.Balance(1500, 1200))
    calm = panel.units_gauge.bar.fill.name()
    for left in (1, 0):
        panel.set_units(usage_module.Balance(20, left, renewing=True))
        said = panel.units_gauge.accessibleDescription()
        assert 'Renewal under way' in said and 'quota' not in said and panel.units_gauge.bar.fill.name() == calm


# --- the dictation and the request it becomes ----------------------------------------------------------------------


def test_the_request_a_dictation_opened_is_given_once_and_dies_with_the_draft(panel):
    panel.insert_draft_text('Filter the roads')
    panel.draft_request = 'd1'
    assert panel.take_request('Filter the roads') == 'd1' and panel.take_request('Filter the roads') == ''
    panel.draft_request = 'd2'
    panel.input.setText('')  # erased by hand: what is typed next is another request
    panel.input.setText('Something else')
    assert panel.take_request('Something else') == ''


def test_the_request_of_a_dictation_waits_in_the_pile_with_its_message(panel):
    panel.set_working(True)
    panel.set_followup_mode('queue')
    panel.input.setText('dictated')
    panel.draft_request = 'd1'
    panel._on_send()
    panel.input.setText('typed')
    panel._on_send()
    assert [text for text, _posture in panel._queue] == ['dictated', 'typed'] and panel.draft_request == ''
    assert panel.take_request('typed', queued=True) == '' and panel.take_request('dictated', queued=True) == 'd1'
    panel.input.setText('again')
    panel.draft_request = 'd2'
    panel._on_send()
    panel.cancel_queued()  # back in the line, with its request
    assert panel.draft_request == 'd2'


def test_another_text_than_the_one_dictated_is_another_request(panel):
    panel.input.remember('An earlier request')
    for replace in (lambda: panel.use_example('An example'),
                    lambda: panel.input.keyPressEvent(QtGui.QKeyEvent(
                        QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Up, QtCore.Qt.KeyboardModifier.NoModifier))):
        panel.input.setText('dictated')
        panel.draft_request = 'd1'
        replace()
        assert panel.input.text() != 'dictated' and panel.draft_request == ''
    panel.input.setText('dictated')
    panel.draft_request = 'd1'
    panel._write_proposal('and what the menu adds')
    assert panel.draft_request == 'd1' and panel.input.text().startswith('dictated')


def test_a_message_the_controller_puts_in_the_pile_takes_the_request_of_its_own_draft_only(panel):
    panel.input.setText('dictated')
    panel.draft_request = 'd1'
    panel.queue_message('something else', 'act')
    assert panel.draft_request == 'd1' and not panel._queued_requests
    panel.queue_message('dictated', 'act')
    assert panel.draft_request == '' and panel.take_request('dictated', queued=True) == 'd1'


def test_a_new_conversation_forgets_the_requests_waiting(panel):
    panel.set_working(True)
    panel.input.setText('dictated')
    panel.draft_request = 'd1'
    panel.queue_message('dictated', 'act')
    panel.clear_thread()
    assert panel.take_request('dictated', queued=True) == ''


def test_the_gauge_stays_at_the_right_and_loses_its_words_in_a_narrow_panel(panel):
    panel.set_units(usage_module.Balance(1500, 1200))
    panel.show_thread()
    panel.show()
    for width, words in ((400, False), (700, True)):
        panel.resize(width, 400)
        places = []
        for status in ('Took 2 s', ''):
            panel.set_status(status)
            QtWidgets.QApplication.processEvents()
            places.append(panel.units_gauge.geometry().right())
        assert places[0] == places[1] > width - 40, places
        assert panel.units_gauge.label.isVisibleTo(panel.units_gauge) is words


def test_a_request_that_took_a_large_share_of_what_is_left_is_told_once_a_conversation(panel):
    service = Service(panel)

    def request(name, left, charged):
        service.costs.ended(CLOUD, name, 'Took 1 s')
        service.answer(usage(left=left, charged=charged, request=name))

    assert service.costs.large_next() is None  # nothing counted yet
    request('r1', 400, 13_000)
    assert service.costs.large_next() is None
    request('r2', 40, 100_000)  # 10 units of the 40 left
    last, left = service.costs.large_next()
    assert (last.units, left.left) == (10, 40)
    assert service.costs.large_next() is None  # once
    service.costs.new_conversation()
    assert service.costs.large_next() is None  # what the other conversation cost says nothing of this one
    request('r3', 40, 100_000)
    assert service.costs.large_next() is not None


@pytest.mark.parametrize('units, left, large', [(10, 40, True), (9.9, 40, False), (1, 0, False)])
def test_large_means_a_quarter_of_what_is_left(units, left, large):
    assert usage_module.large_request(usage_module.RequestCost(units, True, True),
                                      usage_module.Balance(100, left)) is large
    assert not usage_module.large_request(None, usage_module.Balance(100, left))
    assert not usage_module.large_request(usage_module.RequestCost(units, True, True), None)


def test_a_new_conversation_lets_the_reading_under_way_tell_the_units_left(panel):
    service = Service(panel)
    service.costs.ended(CLOUD, 'r1', 'Took 1 s')
    service.waits.pop(0)[1]()
    service.costs.new_conversation()
    service.asked.pop(0)(usage(left=40, charged=600_000))
    assert panel.units_gauge.left.left == 40 and service.stopped == 0
    assert service.costs.large_next() is None  # that cost is the one of the conversation before
