# Run by QGIS --code (scripts/guardrails_take.sh): the take of "Three guardrails", the cut of the LinkedIn post.
# Scenario and proofs: docs/communication/agent-guardrails/README.md. The plugin filmed is the one mounted in
# /w/plugins, unmodified; this script only types, clicks and answers the cards as a hand would.
#
# Who answers the requests (FM_GUARD_PROVIDER):
#   scripted   a local stand-in for the model that plays tool calls written below. The tools, the cards, the counts,
#              Compare and Undo are the real ones; what is NOT real is the choice of the calls. A rehearsal of the
#              edit, labelled as such in the dock ("repetition-sans-modele") and in the outputs: never published.
#   ollama     a local model (FM_AGENT_MODEL, default qwen3:8b), with --network host.
#   anthropic  FM_AGENT_KEY and FM_AGENT_MODEL; the key lives in the container's auth database only.
from pathlib import Path
exec(compile(Path('/w/scripts/site_videos.py').read_text(encoding='utf-8'), '/w/scripts/site_videos.py', 'exec'), globals())
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

from qgis.core import (  # noqa: E402
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFillSymbol, QgsGeometry, QgsLineSymbol,
    QgsSingleSymbolRenderer,
)
from qgis.PyQt.QtWidgets import QLabel  # noqa: E402

WINDOW = (1920, 1080)
DOCK_WIDTH = 470
GUARD_LANG = os.environ.get('FM_GUARD_LANG', 'fr')
GUARD_PROVIDER = os.environ.get('FM_GUARD_PROVIDER', 'scripted')
GUARD_MODEL = os.environ.get('FM_AGENT_MODEL', '')
GUARD_KEY = os.environ.get('FM_AGENT_KEY', '')
AREA = (-1.985, 43.295, -1.948, 43.324)
AREA_WKT = 'POLYGON((-1.985 43.295,-1.948 43.295,-1.948 43.324,-1.985 43.324,-1.985 43.295))'
METRIC = 'EPSG:25830'
ZONE_FILE = '/w/data/zone_inondable_urumea_t100.gpkg'
TEXT = {
    'fr': {'r1': "Ajoute les bâtiments, les voies et la rivière Urumea à Saint-Sébastien, avec la zone inondable.",
           'r1_file': " La zone inondable officielle est dans le fichier {}.",
           'r2': "Garde les bâtiments à moins de 500 m de la rivière, dans la zone inondable.",
           'buildings': 'Bâtiments', 'roads': 'Voies', 'river': 'Urumea', 'zone': 'Zone inondable T100',
           'said1': "Les bâtiments, les voies, l'Urumea et la zone inondable officielle sont dans le projet.",
           'said2': "C'est fait. Chaque étape affiche son compte ci-dessus."},
    'en': {'r1': "Add the buildings, the roads and the Urumea river in San Sebastián, with the flood zone.",
           'r1_file': " The official flood zone is in the file {}.",
           'r2': "Keep the buildings within 500 m of the river, inside the flood zone.",
           'buildings': 'Buildings', 'roads': 'Roads', 'river': 'Urumea', 'zone': 'Flood zone T100',
           'said1': "The buildings, the roads, the Urumea and the official flood zone are in the project.",
           'said2': "Done. Each step shows its count above."},
}[GUARD_LANG]
GUARD = {'cards': [], 'total': None}


# ------------------------------------------------------------------ the stand-in for the model (rehearsal only)
def _sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode("utf-8")


def said(text):
    return _sse({"type": "message_start", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
                {"type": "message_stop"})


def called(*calls):
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": 5, "output_tokens": 0}}}]
    for index, (name, arguments) in enumerate(calls):
        events += [{"type": "content_block_start", "index": index,
                    "content_block": {"type": "tool_use", "id": f"toolu_{name}_{index}_{int(time.time() * 1000) % 100000}",
                                      "name": name, "input": {}}},
                   {"type": "content_block_delta", "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(arguments)}},
                   {"type": "content_block_stop", "index": index}]
    events += [{"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 3}},
               {"type": "message_stop"}]
    return _sse(*events)


class Scripted:
    """Speaks the streaming format of the Messages API on 127.0.0.1 and plays ``script`` in order: ``("call", name,
    arguments)`` or ``("say", text)``. An OpenStreetMap call that fails is asked again, from the other server then
    from the first one, as its error tells a model to; after that the script goes on."""

    SERVERS = ('overpass_fr', 'overpass_de')

    def __init__(self):
        self.script = []
        self.last = None
        self.retries = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                payload = owner.answer(body)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for start in range(0, len(payload), 400):
                        self.wfile.write(payload[start:start + 400])
                        self.wfile.flush()
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def _failed(body):
        messages = body.get('messages') or []
        content = messages[-1].get('content') if messages else None
        return isinstance(content, list) and any(
            isinstance(part, dict) and part.get('type') == 'tool_result' and part.get('is_error') for part in content)

    def answer(self, body):
        if self.last is not None and self.last[0] == 'add_osm_features' and self._failed(body) and self.retries < 3:
            self.retries += 1
            name, arguments = self.last
            arguments = dict(arguments, platform=self.SERVERS[self.retries % 2])
            self.last = (name, arguments)
            return called((name, arguments))
        self.retries = 0
        if not self.script:
            self.last = None
            return said("(rien d'autre de prévu)")
        kind, *rest = self.script.pop(0)
        if kind == 'say':
            self.last = None
            return said(rest[0])
        self.last = (rest[0], rest[1])
        return called((rest[0], rest[1]))


def osm(key, value=''):
    tag = {'key': key, 'value': value} if value else {'key': key}
    return ('call', 'add_osm_features', {'tags': [tag], 'extent_wkt': AREA_WKT, 'crs': 'EPSG:4326'})


def script_first():
    """What the stand-in plays for the first request: the place, three layers of OpenStreetMap, the official file."""
    if GUARD_PROVIDER == 'scripted':
        STATE['scripted'].script = [
            ('call', 'find_place', {'query': 'Donostia-San Sebastián', 'platform': 'photon', 'limit': 1}),
            osm('building'), osm('highway'), osm('waterway', 'river'),
            ('call', 'add_layer', {'source': ZONE_FILE, 'name': TEXT['zone']}),
            ('say', TEXT['said1'])]


def tidy_layers():
    """Rehearsal only: the names a person would give the layers, the river kept to the Urumea, a plain style.
    A real model is asked to do it in words; here it is done between the two requests and said in the outputs."""
    project = QgsProject.instance()
    found = {}
    for item in project.mapLayers().values():
        if not isinstance(item, QgsVectorLayer):
            continue
        name = item.name().lower()
        polygons = item.geometryType() == Qgis.GeometryType.Polygon
        lines = item.geometryType() == Qgis.GeometryType.Line
        if 'building' in name and polygons:
            found['buildings'] = item
        elif 'highway' in name and lines:
            found['roads'] = item
        elif 'waterway' in name and lines:
            found['river'] = item
        elif item.source().startswith(ZONE_FILE) or 'inond' in name or 'flood' in name:
            found['zone'] = item
    GUARD['layers'] = {key: item.id() for key, item in found.items()}
    missing = [key for key in ('buildings', 'roads', 'river', 'zone') if key not in found]
    if missing:  # a server of OpenStreetMap that did not answer: the take is not the one to edit
        raise RuntimeError('Layers missing after the first request: ' + ', '.join(missing))
    log('layers found ' + json.dumps({k: project.mapLayer(i).name() for k, i in GUARD['layers'].items()}, ensure_ascii=False))
    if GUARD_PROVIDER != 'scripted':
        return
    styles = {'buildings': QgsFillSymbol.createSimple({'color': '#c8a985', 'outline_color': '#8f7d66', 'outline_width': '0.08'}),
              'roads': QgsLineSymbol.createSimple({'line_color': '#9a958c', 'line_width': '0.2'}),
              'river': QgsLineSymbol.createSimple({'line_color': '#2185bd', 'line_width': '1.6'}),
              'zone': QgsFillSymbol.createSimple({'color': '120,170,220,90', 'outline_color': '#4a86c5', 'outline_width': '0.3'})}
    for key, item in found.items():
        item.setName(TEXT[key])
        item.setRenderer(QgsSingleSymbolRenderer(styles[key]))
        item.triggerRepaint()
    if 'river' in found:
        found['river'].setSubsetString("\"name\" IN ('Urumea', 'Urumea ibaia')")
    root = project.layerTreeRoot()
    kept = {item.id() for item in found.values()}
    for node in root.findLayers():  # what OpenStreetMap also returned for a tag (points of a building...) is hidden
        if node.layerId() not in kept:
            node.setItemVisibilityChecked(False)
            log('hidden: ' + node.name())
    for key in ('zone', 'roads', 'buildings', 'river'):  # bottom to top
        if key in found:
            node = root.findLayer(found[key].id())
            clone = node.clone()
            root.insertChildNode(0, clone)
            root.removeChildNode(node)


def guard_layer(key):
    return QgsProject.instance().mapLayer(GUARD.get('layers', {}).get(key, ''))


def script_second():
    if GUARD_PROVIDER == 'scripted':
        river, buildings, zone = (guard_layer(k).name() for k in ('river', 'buildings', 'zone'))
        STATE['scripted'].script = [
            ('call', 'cross_filter', {'source_layer': river, 'target_layers': [buildings], 'predicates': ['Intersect'],
                                      'buffer': 500, 'selected_only': False}),
            ('call', 'cross_filter', {'source_layer': zone, 'target_layers': [buildings], 'predicates': ['Intersect'],
                                      'operator': 'AND', 'selected_only': False}),
            ('say', TEXT['said2'])]


# ------------------------------------------------------------------ the take
def guard_empty():
    canvas = prepare_window()
    iface.newProject(False)  # an empty map: a new profile shows the welcome page of QGIS over the canvas
    project = QgsProject.instance()
    metric = QgsCoordinateReferenceSystem(METRIC)
    project.setCrs(metric)
    canvas.setDestinationCrs(metric)
    bounds = QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'), metric, project).transformBoundingBox(
        QgsRectangle(*AREA))
    STATE['scene_rect'] = bounds
    STATE['boot_extent'] = bounds
    canvas.setExtent(bounds)
    canvas.setRenderFlag(True)
    canvas.refresh()


def restore_view():
    """The same frame for the whole take. Never from the extent of a filtered layer: it comes back empty."""
    canvas = iface.mapCanvas()
    metric = QgsCoordinateReferenceSystem(METRIC)
    if QgsProject.instance().crs() != metric:  # QGIS gives an empty project the CRS of its first layer
        QgsProject.instance().setCrs(metric)
        canvas.setDestinationCrs(metric)
    canvas.setRenderFlag(True)
    canvas.setExtent(STATE['scene_rect'])
    canvas.refresh()


def guard_agent_setup():
    from qgis.core import QgsSettings
    from filter_mate.adapters.agent.settings import (
        AgentSettings, save_settings, load_settings, read_posture, store_key, target_of)
    chat = agent_chat()
    QgsSettings().setValue('FilterMate/agent/setup_offered_version', chat.plugin_version())
    QgsSettings().setValue('FilterMate/agent/starter_sources_offered', '1')
    QgsApplication.authManager().setMasterPassword('fm-video-take', True)
    # The mode is left as installed (Act; 5.1.4 has no level any more). OpenStreetMap and a geocoder are ticked, as the README says.
    common = dict(consent=True, enabled_sources=('overpass_fr', 'overpass_de', 'photon'), memory=False,
                  keep_request_history=False)
    if GUARD_PROVIDER == 'scripted':
        STATE['scripted'] = Scripted()
        url = STATE['scripted'].url
        authcfg = store_key('sk-rehearsal-not-a-key')
        save_settings(AgentSettings(preset='anthropic', model='repetition-sans-modele', base_url=url, authcfg=authcfg,
                                    consent_target=target_of('anthropic', url), key_target=target_of('anthropic', url),
                                    tool_families=False, **common))
    elif GUARD_PROVIDER == 'anthropic':
        if not GUARD_KEY or not GUARD_MODEL:
            raise RuntimeError('anthropic needs FM_AGENT_KEY and FM_AGENT_MODEL; no model id is guessed')
        authcfg = store_key(GUARD_KEY)
        save_settings(AgentSettings(preset='anthropic', model=GUARD_MODEL, authcfg=authcfg,
                                    consent_target='https://api.anthropic.com', key_target='https://api.anthropic.com',
                                    **common))
    else:
        # A local model reads the tools slowly: QGIS stopped waiting after its 60 s (take local1, qwen3:8b).
        QgsSettings().setValue('/qgis/networkAndProxy/networkTimeout', 600000)
        save_settings(AgentSettings(preset='ollama', model=GUARD_MODEL or 'qwen3:8b',
                                    consent_target='http://localhost:11434', **common))
    chat._settings_dialog = lambda: False
    chat.open_settings = lambda: False
    chat._refresh_ready()
    chat.new_conversation()
    install_demo_trace('guardrails')
    previous = chat.on_tool_end

    def end(call, result):
        log('tool ' + call.name + (' ERROR' if result.is_error else ' OK'))
        REC.event('tool', name=call.name, is_error=bool(result.is_error))
        value = previous(call, result)
        QTimer.singleShot(500, restore_view)
        return value

    chat.on_tool_end = end
    values = load_settings()
    log(f'guardrails provider={GUARD_PROVIDER} model={values.model} mode={read_posture()} '
        f'sources={values.enabled_sources} plugin={chat.plugin_version()}')


def align_dock():
    iface.mainWindow().resizeDocks([dock()], [DOCK_WIDTH], Qt.Orientation.Horizontal)
    dock()._fm_sections.open_top('agent')
    iface.mapCanvas().setRenderFlag(True)


def note_geometry():
    """Where the map and the dock are in the frames, for the edit."""
    mw = iface.mainWindow()
    Path(OUT, 'geometry.json').write_text(json.dumps(
        {'window': [mw.width(), mw.height()], 'canvas': box(resolve('canvas')), 'dock': box(resolve('dock')),
         'thread': box(resolve(lambda: agent_panel().thread)), 'input': box(resolve(lambda: agent_panel().input)),
         'provider': GUARD_PROVIDER, 'language': GUARD_LANG}, indent=1) + '\n')


def in_view(card):
    """Whether a card of the thread shows whole in its viewport (the thread follows its end only when it was there)."""
    thread = agent_panel().thread
    top = card.mapTo(thread.viewport(), QPoint(0, 0)).y()
    return top >= 0 and top + card.height() <= thread.viewport().height()


def reveal(card):
    """Scroll the thread to a card that waits. Returns whether the plugin had it in view by itself: when it had not,
    the footage shows a card only because this script scrolled, and the outputs of the take say so."""
    shown = in_view(card)
    if not shown:
        agent_panel().thread.ensureWidgetVisible(card, 0, 16)
    return shown


def card_words(card):
    return {'chip': card.chip.text(), 'heading': card.heading.text(), 'layers': [c.text() for c in card._layer_chips],
            'body': card.body.text(), 'reversibility': card.reversibility.text(),
            'buttons': [b.text() for b in (card.no_button, card.yes_button, card.always_button) if b is not None]}


def turn(stage, read_ms=2600, fast=8.0):
    """Re-armed while the agent works on a request. A card that asks is shown at normal speed, read, then answered
    with the cursor: Yes; "Yes for this conversation" when the card offers it for a source of the network; "Continue
    in memory" for the offer to save the work. Several changes asked at once: Allow each, then Answer."""
    seen, state = set(), {'ticks': 0, 'pause': 0}

    def press(button, name, delay):
        def go():
            r = resolve(button)
            REC.event('click', x=r.center().x(), y=r.center().y())
            REC.event('mark', name=name)
            button.click()
        QTimer.singleShot(delay, go)

    def step():
        from filter_mate.ui.widgets.agent_thread import ConfirmCard, QuestionCard
        state['ticks'] += 1
        panel = agent_panel()
        for card in panel.thread.findChildren(ConfirmCard):
            if not card.isVisible() or card.done or id(card) in seen:
                continue
            seen.add(id(card))
            words = card_words(card)
            number = len(GUARD['cards']) + 1
            if '.qgz' in words['body']:  # the offer to save the project and its layers
                button, answer = card.no_button, 'memory'
            elif card.always_button is not None and stage == 'r1':
                button, answer = card.always_button, 'conversation'
            else:
                button, answer = card.yes_button, 'yes'
            GUARD['cards'].append(dict(words, stage=stage, answer=answer, in_view_by_itself=reveal(card)))
            REC.event('speed', factor=1.0)
            REC.event('mark', name=f'card:{stage}:{number}')
            REC.event('point', x=resolve(button).center().x(), y=resolve(button).center().y())
            press(button, f'answer:{stage}:{number}', read_ms)
            QTimer.singleShot(read_ms + 900, lambda: REC.event('speed', factor=fast))
            state['pause'] = state['ticks'] + int((read_ms + 1200) / 250)
            log(f'card {number} ({stage}) {answer}: {words["heading"]} | {words["body"][:160]!r}')
        for card in panel.thread.findChildren(QuestionCard):
            if not card.isVisible() or card._done or id(card) in seen:
                continue
            seen.add(id(card))
            number = len(GUARD['cards']) + 1
            GUARD['cards'].append({'stage': stage, 'answer': 'each allowed', 'grouped': True,
                                   'in_view_by_itself': reveal(card),
                                   'questions': [[label for _button, label in choices] for choices, _o, _f in card._groups]})
            REC.event('speed', factor=1.0)
            REC.event('mark', name=f'card:{stage}:{number}')
            delay = read_ms
            for choices, _other, _field in card._groups:
                press(choices[0][0], f'allow:{stage}:{number}', delay)
                delay += 700
            press(card.answer_button, f'answer:{stage}:{number}', delay + 500)
            QTimer.singleShot(delay + 1400, lambda: REC.event('speed', factor=fast))
            state['pause'] = state['ticks'] + int((delay + 1800) / 250)
            log(f'grouped card {number} ({stage})')
        busy = agent_chat().chat_busy() or panel._working
        if state['ticks'] % 80 == 0:
            log('waiting ' + stage)
        # A card can come once the turn has ended (the offer to save the work): eight quiet ticks before leaving.
        state['quiet'] = 0 if busy or state['ticks'] < state['pause'] else state.get('quiet', 0) + 1
        if state['quiet'] < 8:
            return True
        bar = panel.thread.verticalScrollBar()
        bar.setValue(bar.maximum())  # the end of the thread, where the counts of the steps are
        log('completed ' + stage + ' | ' + panel.thread.toPlainText().replace('\n', ' | ')[-900:])
        return False

    step.max_tries = 2400
    return step


def show_counts():
    """The cards of the two steps of the filter in view, the cursor on the last count: what the second guardrail
    shows. The card that offers to save the work comes after them and pushes them out of the thread."""
    from filter_mate.ui.widgets.agent_thread import ChangeCard
    thread = agent_panel().thread
    cards = [card for card in thread.findChildren(ChangeCard) if card.isVisible()][-2:]
    for card in cards:
        thread.ensureWidgetVisible(card, 0, 12)
    labels = [label for label in cards[-1].findChildren(QLabel) if label.isVisible()]
    count = max(labels, key=lambda label: resolve(label).x())  # the count is the label furthest right
    r = resolve(count)
    REC.event('point', x=r.center().x(), y=r.center().y())
    REC.event('mark', name='counts')
    log('counts in view: ' + ' | '.join(label.text()[:40] for label in labels))


def exact_count(item):
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes([])
    return sum(1 for _ in item.getFeatures(request))


def observe(stage):
    def step():
        restore_view()
        layers = []
        for item in QgsProject.instance().mapLayers().values():
            entry = {'name': item.name(), 'valid': item.isValid(), 'crs': item.crs().authid(), 'provider': item.providerType()}
            if isinstance(item, QgsVectorLayer):
                entry.update(count=exact_count(item), subset=item.subsetString()[:400])
            layers.append(entry)
        from filter_mate.ui.widgets.agent_thread import ChangeCard
        steps = [[label.text() for label in card.findChildren(QLabel)][-1]
                 for card in agent_panel().thread.findChildren(ChangeCard)]
        observation = {'stage': stage, 'provider': GUARD_PROVIDER, 'language': GUARD_LANG, 'layers': layers,
                       'cards': GUARD['cards'], 'step_counts': steps, 'posture': agent_panel().posture(),
                       'thread': agent_panel().thread.toPlainText()}
        Path(OUT, f'{stage}-observed.json').write_text(json.dumps(observation, ensure_ascii=False, indent=2) + '\n')
        REC.event('mark', name='done:' + stage)
        log('observed ' + stage + ' ' + json.dumps({e['name']: e.get('count') for e in layers}, ensure_ascii=False))
    return step


def verify_filter():
    """An independent count, with the geometry engine and none of the plugin's code: the buildings whose footprint
    lies within 500 m of the Urumea and intersects the official zone, in metres (EPSG:25830)."""
    project = QgsProject.instance()
    buildings, river, zone = (guard_layer(k) for k in ('buildings', 'river', 'zone'))
    kept = sorted(f['osm_id'] for f in buildings.getFeatures())
    subset = buildings.subsetString()
    metric = QgsCoordinateReferenceSystem(METRIC)

    def geometries(item, request=None):
        change = QgsCoordinateTransform(item.crs(), metric, project)
        out = []
        for feature in item.getFeatures(request or QgsFeatureRequest()):
            geometry = QgsGeometry(feature.geometry())
            geometry.transform(change)
            out.append((feature, geometry))
        return out

    near = QgsGeometry.unaryUnion([g for _f, g in geometries(river)]).buffer(500, 32)
    flood = QgsGeometry.unaryUnion([g for _f, g in geometries(zone)])
    # Every building, read through a second layer on the same file: the filter of the layer filmed is not touched.
    whole = QgsVectorLayer(buildings.source().split('|subset=')[0], 'all buildings', buildings.providerType())
    if not whole.isValid() or whole.subsetString():
        raise RuntimeError('The buildings cannot be read without their filter: ' + buildings.source()[:200])
    everything = geometries(whole)
    expected = sorted(f['osm_id'] for f, g in everything if g.intersects(near) and g.intersects(flood))
    by_river = sum(1 for _f, g in everything if g.intersects(near))
    GUARD['total'] = len(everything)
    result = {'filter_of_the_layer': subset[:300], 'river_features': river.featureCount(),
              'total_buildings': len(everything), 'within_500_m_of_the_river': by_river,
              'and_in_the_flood_zone': len(expected), 'kept_by_the_filter': len(kept),
              'same_features': kept == expected,
              'only_in_filter': sorted(set(kept) - set(expected))[:20], 'only_in_recount': sorted(set(expected) - set(kept))[:20],
              'method': 'QgsGeometry in EPSG:25830: union of the river buffered 500 m (32 segments), intersects; '
                        'union of the zone, intersects. Identifiers compared (osm_id).'}
    Path(OUT, 'verified-observations.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    log('verified ' + json.dumps({k: v for k, v in result.items() if not k.startswith('only_') and k != 'method'}))
    restore_view()


def ask(stage, text, before=None):
    steps = [(0, lambda: STATE.update(demo_request=stage)), (0, lambda: REC.event('mark', name='ask:' + stage)),
             (300, agent_open)]
    if before is not None:
        steps += [(0, before)]
    steps += act(lambda: agent_panel().input, lambda: agent_panel().input.setFocus(), lead=350, after=300)
    steps += type_into(lambda: agent_panel().input, text, per_char=22)
    steps += [(0, lambda: REC.event('mark', name='typed:' + stage)), hold(500)]
    steps += act(lambda: agent_panel().send_button, lambda: agent_panel().send_button.click(), lead=350, after=300)
    steps += [(0, lambda: REC.event('mark', name='sent:' + stage)), (300, speed(8.0)), (1200, turn(stage)),
              (200, speed(1.0)), (600, wait_idle()), (0, observe(stage)), (700, wait_idle())]
    return steps


def mode_rect(posture):
    def rect():
        menu = agent_panel().mode_button.menu()
        action = agent_panel()._mode_actions[posture][0]
        r = menu.actionGeometry(action)
        origin = iface.mainWindow().mapToGlobal(QPoint(0, 0))
        return QRect(menu.mapToGlobal(r.topLeft()) - origin, r.size())
    return rect


def pick_mode(posture):
    """The menu of the mode button, opened and read, then the mode picked with the cursor."""
    def open_menu():
        REC.event('mark', name='mode:menu')
        QTimer.singleShot(0, agent_panel().mode_button.showMenu)  # the menu runs its own loop: the steps go on

    def choose():
        r = resolve(mode_rect(posture))
        REC.event('click', x=r.center().x(), y=r.center().y())
        agent_panel()._mode_actions[posture][0].trigger()
        agent_panel().mode_button.menu().close()
        REC.event('mark', name='mode:' + posture)
        log(f'mode now {agent_panel().posture()} | line: {agent_panel().input.placeholderText()!r}')

    steps = act(lambda: agent_panel().mode_button, open_menu, lead=500, after=400)
    steps += [(1500, point(mode_rect(posture))), (900, choose), hold(900)]
    return steps


def swipe_item():
    return next((item for item in iface.mapCanvas().scene().items() if hasattr(item, 'set_fraction')), None)


def swipe_to(fraction, name):
    def step():
        item = swipe_item()
        if item is None:
            raise RuntimeError('Compare is on but no line was found on the map')
        item.set_fraction(fraction)
        r = resolve('canvas')
        REC.event('point', x=r.x() + int(r.width() * fraction), y=r.center().y())
        REC.event('mark', name=name)
    return step


def glide(start, end, name, steps=14, each=70):
    return [(each, swipe_to(start + (end - start) * (n + 1) / steps, name if n == steps - 1 else 'glide'))
            for n in range(steps)]


def press_dock(name, mark_name):
    return act(name, lambda: (getattr(dock(), name).click(), REC.event('mark', name=mark_name)), lead=500, after=400)


def after_turn(stage):
    return lambda: REC.event('mark', name=stage)


def proof():
    buildings = guard_layer('buildings')
    final = {'kept': exact_count(buildings), 'total': GUARD['total'], 'undo_restored_all': STATE.get('undone') == GUARD['total'],
             'redo_gave_back': STATE.get('redone')}
    Path(OUT, 'proof.json').write_text(json.dumps(final, ensure_ascii=False, indent=2) + '\n')
    REC.event('mark', name='proof')
    log('proof ' + json.dumps(final))


def remember(key):
    def step():
        STATE[key] = exact_count(guard_layer('buildings'))
        restore_view()
        log(f'{key} {STATE[key]}')
    return step


FIRST = TEXT['r1'] + (TEXT['r1_file'].format(ZONE_FILE) if GUARD_PROVIDER != 'scripted' else '')
STEPS = [(1000, guard_empty), (3000, open_plugin), (8000, size_dock), (1500, wait_idle()), (600, guard_agent_setup),
         (400, agent_open), (800, align_dock), (800, wait_idle()), (0, note_geometry), (500, rec_start),
         (0, cam('full', dur=0)), hold(1500), still('empty')]
# 1. An empty project, the Act mode: one sentence, the data arrives.
STEPS += ask('r1', FIRST, before=script_first)
STEPS += [(0, tidy_layers), (900, wait_idle()), (0, restore_view), (900, wait_idle()), hold(1800), still('data')]
# 2. Propose: the agent asks before it acts.
STEPS += pick_mode('propose')
STEPS += ask('r2', TEXT['r2'], before=script_second)
STEPS += [(0, verify_filter), (700, wait_idle()), (300, show_counts), hold(2600), still('filtered')]
# 3. Compare, then Undo and Redo, the AGENT section still open.
STEPS += press_dock('pushButton_action_compare', 'compare:on')
STEPS += [(1800, wait_idle()), (600, swipe_to(0.5, 'compare:middle')), hold(900)]
STEPS += glide(0.5, 0.2, 'compare:left') + [hold(900)] + glide(0.2, 0.8, 'compare:right') + [hold(900)]
STEPS += glide(0.8, 0.5, 'compare:back') + [hold(600)]
STEPS += press_dock('pushButton_action_compare', 'compare:off')
STEPS += [(900, wait_idle())]
STEPS += press_dock('pushButton_action_undo_filter', 'undo')
STEPS += [(1500, wait_idle()), (0, remember('undone')), (700, wait_idle()), hold(1600), still('undone')]
STEPS += press_dock('pushButton_action_redo_filter', 'redo')
STEPS += [(1500, wait_idle()), (0, remember('redone')), (700, wait_idle()), hold(1600), still('redone')]
# 4. The proof: the count over the total, held.
STEPS += [(0, proof), hold(3000), still('proof'), (0, stop_recording), (500, quit_when_idle)]
log(f'guardrails scene: {len(STEPS)} steps, provider {GUARD_PROVIDER}, language {GUARD_LANG}')

# A persistent Qt timer for the steps (as scripts/urumea_linkedin_capture.py): the base's first singleShot calls step
# 0, then hands over to this runner, which also runs inside the loop of a menu or of a card that waits.
RUN_CLOCK = {'index': None, 'tries': 0, 'due': 0.0}
RUN_TIMER = QTimer()
RUN_TIMER.setInterval(10)


def run_steps(i=0, tries=0):
    if i >= len(STEPS):
        RUN_TIMER.stop()
        return
    RUN_CLOCK.update(index=i, tries=tries, due=time.monotonic() + STEPS[i][0] / 1000)
    RUN_TIMER.start()


def tick_steps():
    if RUN_CLOCK['index'] is None or time.monotonic() < RUN_CLOCK['due']:
        return
    index = RUN_CLOCK['index']
    _delay, fn = STEPS[index]
    RUN['at'] = index
    RUN_CLOCK['index'] = None  # a step that opens a loop of its own (a menu) must not run twice
    if RUN_CLOCK['tries'] == 0:
        log(f'--- step {index} {getattr(fn, "__name__", fn)}')
    try:
        again = fn() is True
    except Exception:
        RUN_TIMER.stop()
        capture_failed(traceback.format_exc())
        return
    if again:
        tries = RUN_CLOCK['tries'] + 1
        if tries > getattr(fn, 'max_tries', 400):
            RUN_TIMER.stop()
            capture_failed('timeout at step ' + str(index))
            return
        RUN_CLOCK.update(index=index, tries=tries, due=time.monotonic() + 0.25)
    else:
        run_steps(index + 1)


RUN_TIMER.timeout.connect(tick_steps)
