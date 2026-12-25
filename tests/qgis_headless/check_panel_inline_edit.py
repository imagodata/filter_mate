"""PR 4: edit six widget kinds inside a real panel, with the spatial bench's disposable project and plugin.

Run with the same Docker/Xvfb command as check_panel_spatial_filter.py, replacing its script name with this one.
Only GeoPackage fixtures are needed; no native task is running when the final project-change check clears them.
"""
import copy
import os
import runpy

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QScrollArea, QStyle, QStyleOptionGroupBox, QToolButton,
)

os.environ['FM_ONLY'] = 'inline'
REPO = os.environ.get('FM_REPO', '/src')
H = runpy.run_path(os.path.join(REPO, 'tests/qgis_headless/check_panel_spatial_filter.py'))


def require(label, condition, detail=''):
    if not H['check'](label, condition, detail):
        raise AssertionError(label)


def scroll_to(widget):
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    if parent is not None:
        parent.ensureWidgetVisible(widget, 10, 50)
    return parent


def capture(name, widget=None):
    folder = os.environ.get('FM_INLINE_CAPTURE')
    if folder:
        (widget or H['dock']()).grab().save(os.path.join(folder, name + '.png'))


def title_rect(group):
    option = QStyleOptionGroupBox()
    option.initFrom(group)
    option.text = group.title()
    option.subControls = QStyle.SubControl.SC_GroupBoxLabel | QStyle.SubControl.SC_GroupBoxCheckBox
    title = group.style().subControlRect(QStyle.ComplexControl.CC_GroupBox, option,
                                         QStyle.SubControl.SC_GroupBoxLabel, group)
    check = group.style().subControlRect(QStyle.ComplexControl.CC_GroupBox, option,
                                         QStyle.SubControl.SC_GroupBoxCheckBox, group)
    return title.united(check)


def s_edit_widgets():
    c, d = H['controller'](), H['dock']()
    e = d._fm_layout_editor
    spatial = H['spatial']('pop_gpkg', ['bat_gpkg'], ('west',))
    pid = H['panel']('Inline forms', [spatial,
        ('range', 'bat_gpkg', dict(field='n'), {}),
        ('values', 'mro_gpkg', dict(field='name'), {}),
        ('stat', 'bat_gpkg', dict(aggregate='count'), {}),
        ('chart', 'bat_gpkg', dict(field='n'), {}),
        ('summary', 'bat_gpkg', dict(field='n', statistics=['count', 'mean']), {})])
    yield H['settled'](1)
    tab = c.tab(pid)
    baseline = copy.deepcopy(H['stored'](pid))
    filtering = H['filtering_seen']()
    ids = [row['id'] for row in baseline['rows']]
    chosen = baseline['rows'][0]['chosen']
    require('inline: the editing session opens', e.begin_panel(tab.host_id()))
    yield H['later'](1)
    active = [c._inline.form(key) for key in ids]
    require('inline: all six kinds have their own form', all(active) and len(active) == 6)
    require('inline: the statistics form holds its statistics',
            c._inline.form(ids[5]).description().get('statistics') == ['count', 'mean'])
    require('inline: settings stay in their rows, without a widget window or Save button',
            all(not f.isWindow() and f.parentWidget() is e.rows[key].holder and f.buttons.isHidden()
                for key, f in zip(ids, active)))
    require('inline: settings are enabled while use-time choices are hidden and frozen',
            all(f.isEnabled() and tab.control(key).isHidden() and not tab.control(key).isEnabled()
                for key, f in zip(ids, active)))
    capture('inline-rows')

    def line_of(key):
        return tab._views[key][3].findChild(QLabel, 'label_module_row_settings_' + key.replace('.', '_'))

    require('inline: every form is folded, a line of its settings under the name of its row',
            all(f.isHidden() for f in active) and all(line_of(key).isVisible() and line_of(key).text() for key in ids),
            [(f.isHidden(), line_of(key).text()) for key, f in zip(ids, active)])
    folded = tab.sizeHint().height()
    tab.open_form(ids[0])
    yield H['later'](.4)
    require('inline: the settings of one row unfold, those of the others stay folded',
            active[0].isVisible() and all(f.isHidden() for f in active[1:]) and not line_of(ids[0]).isVisible())
    require('inline: a spatial filter folds the eight settings few widgets change',
            active[0].more.isVisible() and not active[0].more.isChecked() and active[0].buffer.isHidden())
    capture('inline-one-form')
    tab.open_form(ids[4])
    yield H['later'](.4)
    require('inline: one form at a time', active[4].isVisible() and active[0].isHidden()
            and tab.sizeHint().height() > folded)
    tab.open_form(ids[0])
    yield H['later'](.4)

    form = c._inline.form(ids[0])
    scroll_to(form.title)
    yield H['later'](.2)
    QApplication.setActiveWindow(d.window())
    form.title.setFocus()
    form.title.selectAll()
    QTest.keyClicks(form.title, 'Source choice')
    yield H['later'](.7)
    require('inline: a typed name is saved without replacing its editor or choice',
            H['row_of'](pid)['title'] == 'Source choice' and c._inline.form(ids[0]) is form
            and H['row_of'](pid)['chosen'] == chosen)
    require('inline: typing focus and cursor survive a saved refresh',
            QApplication.focusWidget() is form.title and form.title.cursorPosition() == len('Source choice'),
            (QApplication.focusWidget(), form.title.cursorPosition()))

    menu = c._inline.menu(ids[0])
    require('inline: the header opens metadata in a nonmodal menu', menu is not None and menu.isVisible())
    menu.findChild(QLineEdit, 'lineEdit_module_widget_title').setText('Source zones')
    menu.findChild(QCheckBox).setChecked(True)
    grid = menu.findChild(H['module']('ui.widgets.icon_grid').IconGrid)
    grid.chosen.emit('layer.png')
    yield H['later'](.5)
    row = H['row_of'](pid)
    require('inline: the header saves name, title visibility and icon',
            (row['title'], row['show_title'], row['icon']) == ('Source zones', True, 'layer.png'))
    require('inline: metadata keeps the spatial choice', row['chosen'] == chosen)

    c._inline.form(ids[3]).title.setText('Building count')
    e.undo()  # flushes the pending keystroke first
    require('inline: Undo takes the last typed setting before its timer fires',
            H['row_of'](pid, 3)['title'] == baseline['rows'][3]['title'])
    e.redo()
    require('inline: Redo refreshes the form from the restored setting',
            c._inline.form(ids[3]).title.text() == 'Building count')
    chart = c._inline.form(ids[4])
    chart.field.setField('"n" * 2')
    chart.label_expression.setField('upper("name")')
    chart.chart_format.setCurrentIndex(chart.chart_format.findData('histogram'))
    chart.summary_scope.setCurrentIndex(chart.summary_scope.findData('layer'))
    yield H['later'](.7)
    saved_chart = H['row_of'](pid, 4)
    require('inline: chart expressions and display settings are saved in place',
            saved_chart.get('data_expression') == '"n" * 2'
            and saved_chart.get('label_expression') == 'upper("name")'
            and saved_chart.get('scope') == 'layer' and saved_chart['mode'] == 'histogram')
    e.undo()
    require('inline: Undo restores the previous chart settings in its form',
            c._inline.form(ids[4]).description().get('field') == 'n'
            and not c._inline.form(ids[4]).description().get('label_expression'))

    current = d.current_layer.id() if d.current_layer is not None else ''
    draft = c.edit_widget(pid, kind='stat')
    require('inline: Add widget opens in the panel, on the current layer',
            not draft.isWindow() and draft.layer.currentData() == current, (draft.isWindow(), current))
    # Every kind registered, once: "cross" is only read, a project that holds one opens it as a spatial filter.
    proposed = [draft.kind.itemData(n) for n in range(draft.kind.count())]
    wanted = set(H['module']('core.modules.kinds').names()) - {'cross'}
    require('inline: Add widget proposes every kind of widget', len(proposed) == len(set(proposed))
            and set(proposed) == wanted, sorted(set(proposed) ^ wanted))
    # ...and one line for the kinds that are one widget (asked on 21/12/2026): the figure asked, under its line
    catalogue = H['module']('core.modules.catalogue')
    lines = [draft.entry.itemData(n) for n in range(draft.entry.count())]
    figures, views = draft.variants['stat'], draft.variants['results']
    require('inline: Add widget lists one line for the kinds that are one widget',
            lines == list(catalogue.entries()) and len(lines) == 10 and not draft.entry.isHidden()
            and draft.kind.isHidden(), lines)
    require('inline: a figure or its table is chosen under the line of the figures',
            draft.entry.currentData() == 'stat' and not figures.isHidden() and figures.current() == 'stat'
            and views.isHidden(), (draft.entry.currentData(), figures.isHidden(), figures.current(), views.isHidden()))
    draft.title.setText('New count')
    c._inline.flush()
    require('inline: a valid new widget keeps the form it was typed in',
            len(H['stored'](pid)['rows']) == 7 and c._inline.form(H['row_of'](pid, 6)['id']) is draft)
    require('inline: editing never changes FILTERING', H['filtering_seen']() == filtering)

    require('inline: Discard ends the session', e.abandon())
    yield H['later'](.5)
    require('inline: Discard restores settings and removes the added widget',
            H['stored'](pid)['rows'] == baseline['rows'] and not c._inline.forms)
    require('inline: use-time controls return after Discard', all(not tab.control(key).isHidden() for key in ids))

    require('inline: another session opens', e.begin_panel(tab.host_id()))
    c._inline.form(ids[0]).buffer.setValue(42.5)
    e.finish()  # no wait for the debounce
    yield H['later'](.3)
    require('inline: Done flushes the last setting and keeps the selected source features',
            H['row_of'](pid)['settings']['buffer_value'] == 42.5 and H['row_of'](pid)['chosen'] == chosen
            and not e.editing and not c._inline.forms)
    H['run'](pid, 'filter')
    yield H['settled'](1, H['over'])
    require('inline: the saved settings still run on the native engine',
            bool(H['stored'](pid)['applied']) and not tab._status.property('error'), H['status'](pid))
    H['run'](pid, 'unfilter')
    yield H['settled'](1, H['over'])

    # A custom widget still belongs to its panel when the layout lends it to FILTERING.
    require('inline: layout editing opens for a moved custom row', e.begin_panel(tab.host_id()))
    c._inline.form(ids[1]).title.setText('Keep before moving')
    require('inline: the custom row moves into FILTERING', e.move_row(ids[3], 'filtering', 0))
    require('inline: following a moved row keeps pending settings in the panel left',
            H['row_of'](pid, 1)['title'] == 'Keep before moving')
    e.finish()
    place = list(e.positions()['filtering'])  # out of a session: in one, FILTERING also shows the rows of the band
    require('inline: FILTERING opens its own editing session', e.begin_panel('filtering'))
    moved = c._inline.form(ids[3])
    require('inline: the moved row edits in its visible host only',
            moved is not None and moved.parentWidget() is e.rows[ids[3]].holder
            and moved.isEnabled() and c._inline.form(ids[0]) is None)
    # Left by #184: this session put back FILTERING only, not the widget the panel lends it
    lent = copy.deepcopy(H['row_of'](pid, 3))
    moved.title.setText('Named in FILTERING')
    c._inline.flush()
    require('inline: the settings of a lent row are a change of the session that shows it',
            H['row_of'](pid, 3)['title'] == 'Named in FILTERING' and e.changed() and e.undo_button.isEnabled())
    e.undo()
    require('inline: Undo gives the settings of a lent row back', H['row_of'](pid, 3) == lent and not e.changed(),
            H['row_of'](pid, 3))
    e.redo()
    require('inline: Redo too', H['row_of'](pid, 3)['title'] == 'Named in FILTERING')
    require('inline: Discard gives the settings of a lent row back', e.abandon() and H['row_of'](pid, 3) == lent,
            H['row_of'](pid, 3))
    require('inline: another session of FILTERING opens', e.begin_panel('filtering'))
    c.widget_command(c._generation, tab, 'remove', ids[3])
    require('inline: a lent row is removed', ids[3] not in [row['id'] for row in H['stored'](pid)['rows']])
    require('inline: Discard gives it back, in its place in its panel and in FILTERING',
            e.abandon() and [row['id'] for row in H['stored'](pid)['rows']] == ids and H['row_of'](pid, 3) == lent
            and list(e.positions()['filtering']) == place and e.host_of(ids[3]) == 'filtering',
            ([row['id'] for row in H['stored'](pid)['rows']], place, dict(e.positions()), H['row_of'](pid, 3)))
    yield H['later'](.3)

    c.menu_command(pid, 'layout_groups')
    e.finish()
    first = e.rows[ids[0]].holder
    expanded = e.rows[ids[1]].holder
    yield H['later'](.2)
    control = tab.control(ids[1])
    require('inline: the group header sits above its controls',
            title_rect(expanded).bottom() < control.geometry().top(),
            (title_rect(expanded), control.geometry(), expanded.contentsRect()))
    arrow = first.findChild(QToolButton, 'collapseButton')
    require('inline: the group has a visible collapse button',
            arrow is not None and arrow.isVisible() and not arrow.icon().isNull()
            and first.rect().contains(arrow.geometry().center()))
    QTest.mouseClick(arrow, Qt.MouseButton.LeftButton)
    yield H['later'](.2)
    require('inline: a named group remembers its collapsed state',
            H['row_of'](pid).get('collapsed') and first.title())
    require('inline: a collapsed group shows its whole title and hides its control',
            first.rect().contains(title_rect(first)) and tab.control(ids[0]).isHidden(),
            (first.rect(), title_rect(first), tab.control(ids[0]).isHidden()))
    scroll_to(first)
    capture('groups-collapsed')
    capture('first-group-collapsed', first)
    require('inline: grouped settings open', e.begin_panel(tab.host_id()))
    require('inline: a collapsed group expands, its settings folded under its name until asked for',
            not first.isCollapsed() and c._inline.form(ids[0]).isHidden())
    tab.open_form(ids[0])
    yield H['later'](.3)
    require('inline: the settings of a group unfold as those of a row', c._inline.form(ids[0]).isVisible())

    # The entire panel scrolls, including its forms; the shared Done/Discard bar stays in view.
    d.setFloating(True)
    d.resize(400, 650)
    yield H['later'](.7)
    last = c._inline.form(ids[0])  # the one form unfolded: the longest, the spatial filter
    area = scroll_to(last)
    yield H['later'](.5)
    require('inline: a narrow dock scrolls its whole form instead of opening a window',
            area is not None and area.verticalScrollBar().maximum() > 0 and not last.isWindow())
    require('inline: the dock stays narrow', d.width() <= 460, (d.width(), d.minimumSizeHint().width()))
    room = QApplication.primaryScreen().availableGeometry()
    done = e.finish_button
    bottom = done.mapToGlobal(QPoint(0, done.height())).y()
    require('inline: Done stays on screen while the forms scroll',
            done.isVisible() and room.top() <= done.mapToGlobal(QPoint(0, 0)).y() and bottom <= room.bottom() + 1,
            (bottom, room.bottom()))
    capture('inline-narrow-groups')
    H['info']('inline: last group title and geometry: ' + repr((e.rows[ids[4]].holder.title(),
              e.rows[ids[4]].holder.contentsRect(), last.geometry(),
              e.rows[ids[4]].holder.layout().geometry(), e.rows[ids[4]].holder.contentsMargins())))
    capture('last-group-editing', e.rows[ids[4]].holder)
    e.finish()
    yield H['later'](.3)
    require('inline: Done restores the group fold without storing a forced expansion',
            e.rows[ids[0]].holder.isCollapsed() and H['row_of'](pid).get('collapsed'))

    require('inline: a final session opens before changing projects', e.begin_panel(tab.host_id()))
    c._inline.form(ids[0]).title.setText('Pending in the old project')
    H['project'].clear()
    yield H['later'](1)
    require('inline: a project change closes forms and drops pending callbacks',
            not e.editing and not c._inline.forms and not c.modules())


def s_catalogue():
    """One line for the kinds that are one widget (asked on 21/12/2026), in the form of a widget, on layers of its own:
    a range of numbers or a period as the field chosen says, a list or a card, a figure or its table."""
    editor_module, catalogue = H['module']('ui.dialogs.module_editor'), H['module']('core.modules.catalogue')
    own = QgsProject()
    works = QgsVectorLayer('Point?crs=EPSG:4326&field=label:string&field=opened:date&field=seen:datetime'
                           '&field=cost:double', 'Works', 'memory')
    dated = QgsVectorLayer('Point?crs=EPSG:4326&field=label:string&field=opened:date', 'Dated', 'memory')
    own.addMapLayers([works, dated])
    form = editor_module.WidgetEditor(project=own, kind='range')
    form.show()
    yield H['later'](.3)

    def state():
        return (form.kind.currentData(), form.entry.currentData(), form.field.currentField()[:2], form.is_valid(),
                form.description().get('kind'))

    def offered():
        combo = form.field.findChild(QComboBox)
        return [combo.itemText(n) for n in range(combo.count())]

    lines = [form.entry.itemData(n) for n in range(form.entry.count())]
    words = [form.entry.itemText(n) for n in range(form.entry.count())]
    require('catalogue: the form lists one line for the kinds that are one widget',
            lines == list(catalogue.entries()) and len(lines) == 10 and form.kind.count() == 14
            and form.entry.isVisible() and not form.kind.isVisible(), lines)
    require('catalogue: a range, « Choose », the results and the figures are named once',
            (words[0], words[1], words[2], words[4]) == (QCoreApplication.translate('RasterExploringPanel', 'Range'),
                                                         QCoreApplication.translate('DockChrome', 'Choose'),
                                                         QCoreApplication.translate('Modules', 'Results'),
                                                         QCoreApplication.translate('Modules', 'Figures'))
            and len(set(words)) == 10, words)
    form.layer.setCurrentIndex(form.layer.findData(works.id()))
    yield H['later'](.2)
    require('catalogue: the fields of a range are the numbers and the days, not the texts',
            {'opened', 'seen', 'cost'} <= set(offered()) and 'label' not in offered(), offered())
    require('catalogue: a range asked for starts on a number',
            state() == ('range', 'range', ('cost', False), True, 'range'), state())
    form.field.setField('opened')
    yield H['later'](.2)
    require('catalogue: a field of days makes it a period, on the same line',
            state() == ('period', 'range', ('opened', False), True, 'period'), state())
    require('catalogue: the numbers and the days stay offered once it is a period',
            {'opened', 'seen', 'cost'} <= set(offered()) and 'label' not in offered(), offered())
    form.field.setField('seen')
    yield H['later'](.2)
    require('catalogue: days with a time are a period too',
            state() == ('period', 'range', ('seen', False), True, 'period'), state())
    form.field.setField('cost')
    yield H['later'](.2)
    require('catalogue: and a number makes it a range again',
            state() == ('range', 'range', ('cost', False), True, 'range'), state())
    form.layer.setCurrentIndex(form.layer.findData(dated.id()))
    yield H['later'](.2)
    require('catalogue: on a layer without a number, the range is a period',
            state() == ('period', 'range', ('opened', False), True, 'period'), state())
    form.layer.setCurrentIndex(form.layer.findData(works.id()))
    yield H['later'](.2)
    views, figures = form.variants['results'], form.variants['stat']
    require('catalogue: neither a list nor a figure to choose under a range',
            not views.isVisible() and not figures.isVisible())
    form.entry.setCurrentIndex(form.entry.findData('results'))
    yield H['later'](.2)
    require('catalogue: the results are a list or a card, chosen under their line',
            form.kind.currentData() == 'results' and views.isVisible() and views.current() == 'results'
            and not figures.isVisible(), (form.kind.currentData(), views.isVisible(), views.current()))
    views.button('record').click()
    yield H['later'](.2)
    require('catalogue: the card of a feature is the same line',
            (form.kind.currentData(), form.entry.currentData(), views.current(), form.description().get('kind'))
            == ('record', 'results', 'record', 'record'), (form.kind.currentData(), form.entry.currentData()))
    form.entry.setCurrentIndex(form.entry.findData('stat'))
    yield H['later'](.2)
    require('catalogue: a figure or its table, chosen under the line of the figures',
            form.kind.currentData() == 'stat' and figures.isVisible() and figures.current() == 'stat'
            and not views.isVisible(), (form.kind.currentData(), figures.isVisible(), figures.current()))
    figures.button('summary').click()
    yield H['later'](.2)
    require('catalogue: the table of the statistics is the same line',
            (form.kind.currentData(), form.entry.currentData(), figures.current()) == ('summary', 'stat', 'summary'),
            (form.kind.currentData(), form.entry.currentData()))
    form.entry.setCurrentIndex(form.entry.findData('results'))
    yield H['later'](.2)
    require('catalogue: a line picked again shows the view it showed last', form.kind.currentData() == 'record',
            form.kind.currentData())
    capture('catalogue-results', form)
    held = editor_module.WidgetEditor({'kind': 'period', 'layer_id': works.id(), 'layer_name': 'Works',
                                       'field': 'seen', 'title': 'Seen'}, project=own)
    held.show()
    yield H['later'](.3)
    require('catalogue: a period kept by a project opens on the line of the ranges, as it was',
            (held.kind.currentData(), held.entry.currentData(), held.field.currentField()[:2], held.is_valid(),
             held.description().get('kind')) == ('period', 'range', ('seen', False), True, 'period'),
            (held.kind.currentData(), held.entry.currentData(), held.field.currentField(), held.is_valid()))
    for editor in (form, held):
        editor.close()
        editor.deleteLater()
    yield H['later'](.3)  # the forms go before the layers they read


def s_views():
    """« List · Card » on the widget (asked on 21/12/2026): the results that stand alone in a panel turn into the card
    of the feature chosen and back as they were, and no filter moves; beside the card of the same choice they offer
    nothing."""
    c = H['controller']()
    pid = H['panel']('One view', [('results', 'bat_gpkg', dict(field='name', fields=['n']), {})])
    yield H['settled'](1.5)
    tab, key = c.tab(pid), H['row_of'](pid)['id']
    results = tab.control(key)
    require('views: the results of the panel list its features',
            type(results).__name__ == 'ResultsControl' and bool(results.table.lines), type(results).__name__)
    words = [results.views.button(name).text() for name in results.views.keys()]
    require('views: alone in their panel, they offer « List · Card »', results.views.isVisible()
            and results.views.current() == 'results' and words == [
                QCoreApplication.translate('Modules', 'List'), QCoreApplication.translate('ReadyDuos', 'Card')],
            (results.views.isVisible(), words))
    name = results.table.lines[0][0]
    results.table.line_clicked.emit(0)
    yield H['settled'](1.5)
    chosen = H['row_of'](pid)['chosen']
    require('views: a line clicked is the feature chosen', len(chosen) == 1 and H['row_of'](pid).get('name') == name,
            H['row_of'](pid))
    layers = ('pop_gpkg', 'bat_gpkg', 'mro_gpkg')
    before, sorted_as = H['subsets'](*layers), {k: H['row_of'](pid)[k] for k in ('sort', 'descending', 'lines')}
    scroll_to(results.views)
    QTest.mouseClick(results.views.button('record'), Qt.MouseButton.LeftButton)
    yield H['settled'](1.5)
    card, row = tab.control(key), H['row_of'](pid)
    require('views: « Card » clicked, the card of that feature takes the place of the results',
            type(card).__name__ == 'RecordControl' and card.isVisible() and card.title.text() == name
            and (row['kind'], row['chosen'], row.get('name')) == ('record', chosen, name),
            (type(card).__name__, card.title.text() if hasattr(card, 'title') else '', row))
    require('views: it shows « Card » pressed, and no filter moved', card.views.isVisible()
            and card.views.current() == 'record' and H['subsets'](*layers) == before and H['over'](),
            H['changed'](before, H['subsets'](*layers)))
    capture('views_card', tab)
    QTest.mouseClick(card.views.button('results'), Qt.MouseButton.LeftButton)
    yield H['settled'](1.5)
    again, row = tab.control(key), H['row_of'](pid)
    shown = again.table.lines[again.table.current][0] if type(again).__name__ == 'ResultsControl' and (
        0 <= again.table.current < len(again.table.lines)) else None
    require('views: « List » clicked, the results come back as they were, on the line of that feature',
            shown == name and (row['kind'], row['chosen']) == ('results', chosen)
            and {k: row[k] for k in sorted_as} == sorted_as and H['subsets'](*layers) == before,
            (type(again).__name__, shown, row))
    rows, model = H['module']('adapters.modules.rows'), H['module']('core.modules.model')
    modules = c.modules()
    beside = rows.create_row(modules, pid, 'record', layer=H['layer']('bat_gpkg').id(), field='name')
    c.save(model.with_row(modules, pid, beside))
    yield H['settled'](1.5)
    require('views: beside the card of the same choice, neither offers to be turned into the other',
            not tab.control(key).views.isVisible() and not tab.control(beside['id']).views.isVisible(),
            (tab.control(key).views.isVisible(), tab.control(beside['id']).views.isVisible()))
    H['remove'](pid)
    yield H['settled'](1)


# s_views first: s_edit_widgets ends on a cleared project (the layers of the stores go with it).
H['STEPS'][:] = [H['s_setup'], H['s_open_plugin'], s_views, s_edit_widgets, s_catalogue, H['s_finish']]
