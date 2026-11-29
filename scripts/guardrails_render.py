"""Edit a take of scripts/guardrails_capture.py into "Three guardrails", the cut of the LinkedIn post (4:5, 48 s).

    python3 guardrails_render.py --take /w/out/<take>/urumea [--lang fr|en] [--pace 1.0]

A request is given the time to be read (2026-11-29: at 30 s nobody could read what was typed): its words are written
large over the map as they are typed in the dock, and stay a moment after they are sent. ``--pace`` stretches or
shortens every shot (1.2: a fifth slower).

The captions say what the plugin does (2026-11-29: "put forward the Undo / Redo history, what the filter can do"):
the opening names the filter and the history, and under the headline of a shot a second line follows each gesture
(Compare, Undo, Redo) with the counts of the take.

Every picture is a frame of the take (the real plugin in a real QGIS): the map on top, a magnified strip of the dock
under it, a caption below. Nothing is drawn but the cursor, the captions and the end card. Waits are shortened and the
film says so. A take whose model was played (provider "scripted") is stamped as a rehearsal on every frame and in its
file name: it is never published.
"""
import argparse
import bisect
import hashlib
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1350, 25
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
BG = (15, 31, 44)
INK = (247, 250, 251)
BLUE = (63, 178, 211)
AMBER = (242, 186, 71)
RED = (196, 52, 44)
MAP_BOX = (0, 86, W, 86 + 560)       # where the map goes in the film
LOUPE_BOX = (0, 660, W, 660 + 530)   # the magnified strip of the dock: tall enough for a whole card
CAPTION_Y = 1212

TEXT = {
    'fr': {
        'brand': 'FilterMate · extension QGIS gratuite',
        'rehearsal': 'RÉPÉTITION · modèle joué · ne pas publier',
        'fast': 'Séquences réelles · attentes raccourcies',
        'typed': 'Demande tapée dans l\'agent',
        'r1': 'Ajoute les bâtiments, les voies et la rivière Urumea à Saint-Sébastien, avec la zone inondable.',
        'r2': 'Garde les bâtiments à moins de 500 m de la rivière, dans la zone inondable.',
        'credits': '© Contributeurs OpenStreetMap (ODbL) · Zonage d\'inondabilité URA, GeoEuskadi',
        'hook': 'Une phrase filtre vos couches.\nUn clic annule, un clic rétablit.',
        'before': '1. Il demande avant d\'agir.',
        'during': '2. Des filtres spatiaux enchaînés.',
        'during_cards': 'Tampon de 500 m, puis intersection.',
        'during_counts': 'Chaque étape donne son compte.',
        'after': '3. Un historique : Annuler, Rétablir.',
        'after_compare': 'Comparez avant et après.',
        'after_undo': 'Annuler : retour à {total} bâtiments.',
        'after_redo': 'Rétablir : de nouveau {kept}.',
        'proof': '{kept} sur {total}.',
        'proof_small': 'Zonage officiel, crue centennale :\nune intersection, pas un diagnostic.',
        'end': ['L\'agent QGIS qu\'on peut vérifier.', 'Gratuit, open source.',
                'Dans QGIS : Extensions › « FilterMate »', 'Quelle ville ensuite ?'],
    },
    'en': {
        'brand': 'FilterMate · free QGIS plugin',
        'rehearsal': 'REHEARSAL · model played · do not publish',
        'fast': 'Real footage · waits shortened',
        'typed': 'Typed to the agent',
        'r1': 'Add the buildings, the roads and the Urumea river in San Sebastián, with the flood zone.',
        'r2': 'Keep the buildings within 500 m of the river, inside the flood zone.',
        'credits': '© OpenStreetMap contributors (ODbL) · URA flood zoning, GeoEuskadi',
        'hook': 'One sentence filters your layers.\nOne click undoes it, one redoes it.',
        'before': '1. It asks before it acts.',
        'during': '2. Spatial filters, chained.',
        'during_cards': 'A 500 m buffer, then an intersection.',
        'during_counts': 'Every step gives its count.',
        'after': '3. A history: Undo, Redo.',
        'after_compare': 'Compare before and after.',
        'after_undo': 'Undo: back to {total} buildings.',
        'after_redo': 'Redo: {kept} again.',
        'proof': '{kept} of {total}.',
        'proof_small': 'Official zoning, 100-year flood:\nan intersection, not an assessment.',
        'end': ['The QGIS agent you can check.', 'Free, open source.',
                'In QGIS: Plugins › "FilterMate"', 'Which city next?'],
    },
}


def font(size, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)


def number(value, lang):
    text = f'{value:,}'
    return text.replace(',', ' ') if lang == 'fr' else text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--take', type=Path, required=True)
    parser.add_argument('--lang', default=None)
    parser.add_argument('--pace', type=float, default=1.0)
    args = parser.parse_args()
    take = args.take
    meta = json.loads((take / 'meta.json').read_text())
    assert meta.get('status') == 'complete', meta.get('error')
    geometry = json.loads((take / 'geometry.json').read_text())
    lang = args.lang or geometry['language']
    words = TEXT[lang]
    rehearsal = geometry['provider'] == 'scripted'
    proof = json.loads((take / 'proof.json').read_text())
    verified = json.loads((take / 'verified-observations.json').read_text())
    # The film quotes a count only when the independent recount found the same features, and Undo gave all back.
    assert verified['same_features'] and verified['kept_by_the_filter'] == proof['kept'], verified
    assert proof['undo_restored_all'] and proof['redo_gave_back'] == proof['kept'], proof
    times = meta['frames']
    events = meta['events']
    marks = {}
    for event in events:
        if event['kind'] == 'mark':
            marks.setdefault(event['name'], event['t'])
    cursor_events = [(e['t'], e['x'], e['y'], e['kind'] == 'click') for e in events if e['kind'] in ('point', 'click')]
    # What was typed, as the thread kept it: the first request opens the thread; the second is looked for in it.
    first = json.loads((take / 'r1-observed.json').read_text())['thread'].split('\n')[0].strip()
    whole = json.loads((take / 'r2-observed.json').read_text())['thread']
    requests = {'r1': first or words['r1'],
                'r2': next((line.strip() for line in whole.split('\n') if line.strip().startswith(words['r2'][:24])),
                           words['r2'])}
    answers_r2 = sorted(t for name, t in marks.items() if name.startswith('answer:r2:'))

    # ------------------------------------------------------------------ the edit: (source from, source to, seconds)
    # The second Yes is left before the next card comes (the offer to save the work, which the film does not show).
    cards_r2 = sorted(t for name, t in marks.items() if name.startswith('card:r2:'))
    second_yes_until = min([answers_r2[1] + 0.7] + [t - 0.15 for t in cards_r2 if t > answers_r2[1]])
    # Each piece: source from, source to, seconds in the film, the request written over the map (or None), how long
    # it stays there (None: the whole piece), and the line under the caption of the shot (or None).
    shots = [
        ('hook', [(marks['ask:r1'], marks['sent:r1'], 4.6, 'r1', None, None),
                  (marks['sent:r1'], marks['still:data'], 4.2, 'r1', 2.6, None)]),
        ('before', [(marks['mode:menu'] - 0.9, marks['ask:r2'], 2.8, None, None, None),
                    (marks['ask:r2'], marks['sent:r2'], 4.2, 'r2', None, None),
                    (marks['sent:r2'], answers_r2[0] + 0.5, 5.0, 'r2', 2.2, None)]),
        # The second card and its Yes, then the counts of the two steps (the offer to save the work is cut out).
        ('during', [(answers_r2[0] + 0.5, second_yes_until, 3.0, None, None, 'during_cards'),
                    (marks['counts'], marks['still:filtered'], 3.6, None, None, 'during_counts')]),
        # The history is given the time to be seen: Undo and Redo play at about one and a half times their speed.
        ('after', [(marks['compare:on'] - 0.9, marks['compare:off'], 5.4, None, None, 'after_compare'),
                   (marks['undo'] - 0.9, marks['still:undone'], 3.0, None, None, 'after_undo'),
                   (marks['redo'] - 0.9, marks['still:redone'], 2.8, None, None, 'after_redo')]),
        ('proof', [(marks['still:proof'], marks['still:proof'], 4.5, None, None, None)]),
        ('end', [(marks['still:proof'], marks['still:proof'], 4.5, None, None, None)]),
    ]
    timeline = []  # (output start, output end, source start, source end, shot, request, request shown until, under)
    clock = 0.0
    for name, pieces in shots:
        for start, end, seconds, request, stays, under in pieces:
            seconds *= args.pace
            until = clock + (seconds if stays is None else stays * args.pace)
            timeline.append((clock, clock + seconds, start, end, name, request, until, under))
            clock += seconds
    total = clock
    # The counts a caption may quote: the ones the checks above hold true (Undo gave all back, Redo the same kept).
    figures = {'kept': number(proof['kept'], lang), 'total': number(proof['total'], lang)}

    def source_at(out_time):
        for piece, (out_start, out_end, start, end, name, request, until, under) in enumerate(timeline):
            if out_start <= out_time < out_end:
                return (start + (end - start) * (out_time - out_start) / (out_end - out_start), name,
                        (end - start) / (out_end - out_start), request if out_time < until else None, under, piece)
        return timeline[-1][3], timeline[-1][4], 0.0, None, None, len(timeline) - 1

    # A piece that does not follow the one before it in the take is a cut: the strip of the dock jumps there, it does
    # not glide over what lies between (the offer to save the work, under the counts).
    cuts = {index for index in range(1, len(timeline)) if abs(timeline[index][2] - timeline[index - 1][3]) > 0.2}

    def fitted(draw, text, size, width):
        """A bold face of ``size``, smaller if ``text`` would not hold in ``width``."""
        face = font(size, True)
        while size > 30 and draw.textlength(text, font=face) > width:
            size -= 2
            face = font(size, True)
        return face

    def typed_so_far(key, timestamp):
        """The words of a request as far as they are typed at ``timestamp`` of the take, and whether it goes on."""
        text = requests[key]
        # The field is clicked, then typed in: the first letter comes about a second after the mark, and an image
        # of the take shows a letter about a tenth of a second after it is typed (measured on take rep4).
        start, end = marks['ask:' + key] + 1.02, marks['typed:' + key] + 0.12
        share = min(1.0, max(0.0, (timestamp - start) / (end - start)))
        return text[:round(len(text) * share)], share < 1.0

    def wrapped(draw, text, face, width):
        lines, line = [], ''
        for word in text.split(' '):
            trial = (line + ' ' + word).strip()
            if line and draw.textlength(trial, font=face) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        return lines + [line]

    cache = {}

    def raw(timestamp):
        index = max(0, min(len(times) - 1, bisect.bisect_right(times, timestamp) - 1))
        if index not in cache:
            cache.clear()
            cache[index] = Image.open(take / 'frames' / f'{index:06d}.jpg').convert('RGB')
        return cache[index]

    def cursor_at(timestamp):
        """Where the cursor is: it travels to each point in the 0.6 s before it."""
        previous = None
        for moment, x, y, _click in cursor_events:
            if moment <= timestamp:
                previous = (moment, x, y)
                continue
            if previous is None:
                return x, y
            lead = min(0.6, moment - previous[0])
            if timestamp < moment - lead:
                return previous[1], previous[2]
            share = (timestamp - (moment - lead)) / lead
            share = share * share * (3 - 2 * share)
            return previous[1] + (x - previous[1]) * share, previous[2] + (y - previous[2]) * share
        return (previous[1], previous[2]) if previous else None

    def clicked(timestamp, rate):
        window = 0.28 * max(1.0, rate)
        return next(((x, y, (timestamp - moment) / window) for moment, x, y, click in cursor_events
                     if click and 0 <= timestamp - moment <= window), None)

    cx, cy, cw, ch = geometry['canvas']
    dx, dy, dw, dh = geometry['dock']
    map_w, map_h = MAP_BOX[2] - MAP_BOX[0], MAP_BOX[3] - MAP_BOX[1]
    crop_h = int(cw * map_h / map_w)                       # the canvas cut to the shape of its box, centred
    map_crop = (cx, cy + (ch - crop_h) // 2, cx + cw, cy + (ch - crop_h) // 2 + crop_h)
    loupe_w, loupe_h = LOUPE_BOX[2] - LOUPE_BOX[0], LOUPE_BOX[3] - LOUPE_BOX[1]
    strip_h = int(dw * loupe_h / loupe_w)                  # the height of the dock the strip shows
    state = {'centre': dy + dh - strip_h / 2, 'piece': 0}

    def arrow(draw, x, y, scale):
        shape = [(0, 0), (0, 17), (4.5, 13), (8, 20), (10.5, 19), (7, 12), (13, 12)]
        points = [(x + px * scale, y + py * scale) for px, py in shape]
        draw.polygon(points, fill=(20, 24, 28), outline=(255, 255, 255))

    def compose(out_time):
        timestamp, name, rate, request, under, piece = source_at(out_time)
        jump = piece != state['piece'] and piece in cuts
        state['piece'] = piece
        frame = Image.new('RGB', (W, H), BG)
        draw = ImageDraw.Draw(frame)
        if name == 'end':
            draw.text((70, 300), 'FilterMate', font=font(104, True), fill=INK)
            y = 470
            for index, line in enumerate(words['end']):
                face = font(50 if index in (0, 3) else 40, index in (0, 3))
                draw.text((74, y), line, font=face, fill=BLUE if index == 3 else INK)
                y += 96 if index in (0, 2) else 70
            draw.text((74, H - 120), words['credits'], font=font(20), fill=(170, 190, 200))
        else:
            source = raw(timestamp)
            frame.paste(source.crop(map_crop).resize((map_w, map_h), Image.Resampling.LANCZOS), MAP_BOX[:2])
            cursor = cursor_at(timestamp)
            if cursor is not None and cursor[0] >= dx:   # the strip follows the cursor while it is in the dock,
                # kept in its lower third: what a button answers is above it (the words of a card, the thread)
                wanted = min(max(cursor[1] - strip_h * 0.22, dy + strip_h / 2), dy + dh - strip_h / 2)
                state['centre'] = wanted if jump else state['centre'] + (wanted - state['centre']) * 0.22
            top = int(state['centre'] - strip_h / 2)
            strip = source.crop((dx, top, dx + dw, top + strip_h)).resize((loupe_w, loupe_h), Image.Resampling.LANCZOS)
            frame.paste(strip, LOUPE_BOX[:2])
            draw.line((0, LOUPE_BOX[1] - 8, W, LOUPE_BOX[1] - 8), fill=BLUE, width=3)
            if cursor is not None:
                ring = clicked(timestamp, rate)
                for box_, crop, zoom in ((MAP_BOX, map_crop, map_w / cw), (LOUPE_BOX, (dx, top, dx + dw, top + strip_h),
                                                                              loupe_w / dw)):
                    if crop[0] <= cursor[0] < crop[2] and crop[1] <= cursor[1] < crop[3]:
                        x = box_[0] + (cursor[0] - crop[0]) * zoom
                        y = box_[1] + (cursor[1] - crop[1]) * zoom
                        if ring is not None:
                            radius = 14 + 34 * ring[2]
                            draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=AMBER, width=5)
                        arrow(draw, x, y, 2.4)
            draw.rounded_rectangle((MAP_BOX[2] - 470, MAP_BOX[1] + 10, MAP_BOX[2] - 14, MAP_BOX[1] + 44), radius=9,
                                   fill=(15, 31, 44))
            draw.text((MAP_BOX[2] - 456, MAP_BOX[1] + 16), words['fast'], font=font(20), fill=INK)
            if request is not None:   # what is typed, large enough to be read, over the foot of the map
                shown, typing = typed_so_far(request, timestamp)
                face = font(38, True)
                lines = wrapped(draw, requests[request], face, W - 120)
                height = 54 + 50 * len(lines) + 22
                top_ = MAP_BOX[3] - height - 14
                draw.rounded_rectangle((24, top_, W - 24, top_ + height), radius=18, fill=(15, 31, 44),
                                       outline=BLUE, width=3)
                draw.text((48, top_ + 16), words['typed'], font=font(22, True), fill=BLUE)
                left = len(shown)
                for index, line in enumerate(lines):   # the lines keep their place: the words fill them in
                    part = line[:max(0, left)]
                    caret = '▌' if typing and 0 <= left <= len(line) else ''
                    left -= len(line) + 1
                    draw.text((48, top_ + 52 + 50 * index), part + caret, font=face, fill=INK)
            caption = words[name] if name != 'proof' else words['proof'].format(**figures)
            y = CAPTION_Y
            if name == 'proof':
                face = font(62, True)
                draw.text((40, y + 8), caption, font=face, fill=AMBER)
                x = 40 + draw.textlength(caption, font=face) + 34
                for index, line in enumerate(words['proof_small'].split('\n')):
                    draw.text((x, y + 12 + index * 38), line, font=font(28), fill=INK)
            else:
                lines = [(line, INK) for line in caption.split('\n')]
                if under is not None:   # what this gesture shows, under the headline of the shot
                    lines.append((words[under].format(**figures), BLUE))
                for line, colour in lines:
                    draw.text((40, y), line, font=fitted(draw, line, 46, W - 80), fill=colour)
                    y += 60
        draw.rectangle((0, 0, W, 86), fill=BG)
        draw.text((30, 30), words['brand'], font=font(23, True), fill=INK)
        if rehearsal:
            label = words['rehearsal']
            width = draw.textlength(label, font=font(20, True))
            draw.rounded_rectangle((W - width - 42, 22, W - 14, 62), radius=9, fill=RED)
            draw.text((W - width - 28, 30), label, font=font(20, True), fill=(255, 255, 255))
        return frame

    out = take.parent / 'final'
    out.mkdir(exist_ok=True)
    stem = f'trois-garde-fous-{lang}-4x5' + ('-repetition' if rehearsal else '')
    video = out / (stem + '.mp4')
    encode = subprocess.Popen(
        ['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
         '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000', '-shortest',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '96k',
         '-movflags', '+faststart', str(video)], stdin=subprocess.PIPE)
    count = round(total * FPS)
    thumbs = []
    cover_at = round((timeline[0][1] - 0.2) * FPS)   # the opening, its request typed to the end
    for n in range(count):
        frame = compose(n / FPS)
        encode.stdin.write(frame.tobytes())
        if n == cover_at:
            frame.save(out / (stem + '-couverture.jpg'), quality=93)
        if n % (count // 12) == 0 and len(thumbs) < 12:
            thumbs.append((n / FPS, frame.resize((360, 450), Image.Resampling.LANCZOS)))
    encode.stdin.close()
    assert encode.wait() == 0
    sheet = Image.new('RGB', (360 * 6 + 50, 450 * 2 + 30), (23, 31, 38))
    draw = ImageDraw.Draw(sheet)
    for index, (moment, image) in enumerate(thumbs):
        x, y = (index % 6) * 370, (index // 6) * 470
        sheet.paste(image, (x, y))
        draw.text((x + 8, y + 452), f'{moment:.1f} s', font=font(14), fill=(240, 245, 247))
    sheet.save(out / (stem + '-planche.jpg'), quality=90)
    probe = json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration,size:stream=codec_name,width,height,r_frame_rate',
         '-of', 'json', str(video)], text=True))
    subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(video), '-f', 'null', '-'], check=True)
    edl = {'video': video.name, 'duration_s': round(total, 2), 'size': [W, H], 'language': lang,
           'rehearsal_model_played': rehearsal, 'sha256': hashlib.sha256(video.read_bytes()).hexdigest(),
           'shots': [{'shot': name, 'from_s': round(a, 2), 'to_s': round(b, 2), 'source_from_s': round(c, 2),
                      'source_to_s': round(d, 2), 'speed': round((d - c) / (b - a), 1), 'request_shown': request,
                      'caption': words[name] if isinstance(words[name], str) else None,
                      'under': words[under].format(**figures) if under else None}
                     for a, b, c, d, name, request, _until, under in timeline],
           'requests': requests, 'pace': args.pace,
           'counts': proof, 'independent_recount': {k: v for k, v in verified.items() if not k.startswith('only_')},
           'cards': json.loads((take / 'r2-observed.json').read_text())['cards'],
           'probe': probe, 'full_decode_check': 'passed', 'audio': 'silent track (no narrator, no music yet)',
           'publication': 'none'}
    (out / (stem + '.edl.json')).write_text(json.dumps(edl, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'video': str(video), 'duration_s': probe['format']['duration'], 'rehearsal': rehearsal}))


if __name__ == '__main__':
    main()
