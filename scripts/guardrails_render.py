"""Edit a take of scripts/guardrails_capture.py into "Three guardrails", the cut of the LinkedIn post (16:9, 48 s).

    docker run --rm --user "$(id -u):$(id -g)" -v ~/dev/fm-video-guardrails:/w -v "$PWD:/src:ro" fm-video-pdf-lot5 \\
        python3 /src/scripts/guardrails_render.py --take /w/out/<take>/urumea [--lang fr|en] [--pace 1.0]

The picture is the window of QGIS, whole, and a camera that goes to what matters, as in the videos of the site: the
camera, the cursor and the labels are the ones of scripts/site_video_render.py. Asked on 2026-11-29, after a first
edit that stacked the map, a magnified strip of the dock and the request written large: "the request shows twice",
"the whole of QGIS, and zooms as in the earlier videos". So a request is read where it is typed, in the dock, the
camera on its field; nothing writes it a second time.

Every picture is a frame of the take (the real plugin in a real QGIS). Nothing is drawn but the cursor, the labels,
the opening line and the end card. Waits are shortened and the film says so while it does. ``--pace`` stretches or
shortens every shot (1.2: a fifth slower). A take whose model was played (provider "scripted") is stamped as a
rehearsal on every frame and in its file name: it is never published.
"""
import argparse
import bisect
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLEX = HERE.parent / 'resources' / 'fonts'
if (PLEX / 'IBMPlexSans-SemiBold.ttf').exists():   # the typeface of the plugin
    os.environ.setdefault('FM_FONT_BOLD', str(PLEX / 'IBMPlexSans-SemiBold.ttf'))
    os.environ.setdefault('FM_FONT', str(PLEX / 'IBMPlexSans-Regular.ttf'))
os.environ.setdefault('FM_SIZE', '1920x1080')
sys.path.insert(0, str(HERE))

import site_video_render as svr  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

W, H, FPS = svr.OUT_W, svr.OUT_H, svr.FPS
svr.MAX_ZOOM = 4.0                    # the dock fills the picture: what is typed in it is read on a telephone
SAFE_TOP, SAFE_BOTTOM = 0.10, 0.16    # what the labels may cover, kept clear by the camera
BG = (15, 31, 44)
BLUE = (63, 178, 211)
RED = (196, 52, 44)
INK, PAPER, ACCENT = svr.INK, svr.PAPER, svr.ACCENT

TEXT = {
    'fr': {
        'rehearsal': 'RÉPÉTITION · modèle joué · ne pas publier',
        'fast': 'Attente raccourcie',
        'credits': '© Contributeurs OpenStreetMap (ODbL) · Zonage d\'inondabilité URA, GeoEuskadi',
        'opening': ['Une phrase filtre vos couches.', 'Un clic annule, un clic rétablit.'],
        'title': 'FilterMate · l\'agent de QGIS',
        'ask': '1 · Il demande avant d\'agir',
        'filters': '2 · Filtres spatiaux enchaînés : tampon 500 m, puis intersection',
        'counts': '2 · Chaque étape donne son compte',
        'compare': '3 · Historique : comparez avant et après',
        'undo': '3 · Annuler : retour à {total} bâtiments',
        'redo': '3 · Rétablir : de nouveau {kept}',
        'proof': '{kept} bâtiments sur {total}',
        'proof_note': 'Zonage officiel, crue centennale : une intersection, pas un diagnostic',
        'end': ['L\'agent QGIS qu\'on peut vérifier.', 'Gratuit, open source.',
                'Dans QGIS : Extensions › « FilterMate »', 'Quelle ville ensuite ?'],
    },
    'en': {
        'rehearsal': 'REHEARSAL · model played · do not publish',
        'fast': 'Wait shortened',
        'credits': '© OpenStreetMap contributors (ODbL) · URA flood zoning, GeoEuskadi',
        'opening': ['One sentence filters your layers.', 'One click undoes it, one redoes it.'],
        'title': 'FilterMate · the QGIS agent',
        'ask': '1 · It asks before it acts',
        'filters': '2 · Spatial filters, chained: a 500 m buffer, then an intersection',
        'counts': '2 · Every step gives its count',
        'compare': '3 · History: compare before and after',
        'undo': '3 · Undo: back to {total} buildings',
        'redo': '3 · Redo: {kept} again',
        'proof': '{kept} buildings of {total}',
        'proof_note': 'Official zoning, 100-year flood: an intersection, not an assessment',
        'end': ['The QGIS agent you can check.', 'Free, open source.',
                'In QGIS: Plugins › "FilterMate"', 'Which city next?'],
    },
}


class Same:
    """The clock of events already written in the time of the film."""

    @staticmethod
    def out(moment):
        return moment


def number(value, lang):
    text = f'{value:,}'
    return text.replace(',', ' ') if lang == 'fr' else text


def label(text, size, fill, ink, badge=None, widest=0.86):
    """A label of the site videos, its letters made smaller when it would not hold in the picture."""
    image = svr._pill(text, size, fill, ink, badge=badge, pad=(round(size * 0.85), round(size * 0.45)))
    while image.width > widest * W and size > 20:
        size -= 2
        image = svr._pill(text, size, fill, ink, badge=badge, pad=(round(size * 0.85), round(size * 0.45)))
    return image


def faded(image, alpha):
    if alpha >= 1:
        return image
    out = image.copy()
    out.putalpha(out.getchannel('A').point(lambda v: int(v * max(alpha, 0.0))))
    return out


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
    figures = {'kept': number(proof['kept'], lang), 'total': number(proof['total'], lang)}
    times = meta['frames']
    events = meta['events']
    win_w, win_h = meta['size']
    dpr = meta['dpr']
    marks = {}
    for event in events:
        if event['kind'] == 'mark':
            marks.setdefault(event['name'], event['t'])
    pointer = [e for e in events if e['kind'] in ('point', 'click')]
    answers_r2 = sorted(t for name, t in marks.items() if name.startswith('answer:r2:'))
    cards_r2 = sorted(t for name, t in marks.items() if name.startswith('card:r2:'))
    # The second Yes is left before the next card comes (the offer to save the work, which the film does not show).
    second_yes_until = min([answers_r2[1] + 0.7] + [t - 0.15 for t in cards_r2 if t > answers_r2[1]])

    def pointed(moment):
        """Where the cursor was sent last, at ``moment`` of the take."""
        before = [e for e in pointer if e['t'] <= moment + 0.05]
        return (before[-1]['x'], before[-1]['y']) if before else (win_w // 2, win_h // 2)

    # ------------------------------------------------------------------ what the camera frames (window pixels)
    dock_x, _dock_y, dock_w, _dock_h = geometry['dock']
    field = geometry['input']

    def of_dock(top, bottom):
        return [dock_x, top, dock_w, bottom - top]

    wide = [0, 0, win_w, win_h]
    typing = of_dock(field[1] - 120, field[1] + field[3] + 80)          # the field, and the end of the thread
    chosen = [pointed(marks['mode:menu']), pointed(marks['mode:propose'])]
    menu = of_dock(min(y for _x, y in chosen) - 70, max(y for _x, y in chosen) + 40)
    first_card = of_dock(pointed(answers_r2[0])[1] - 215, pointed(answers_r2[0])[1] + 45)
    second_card = of_dock(pointed(answers_r2[1])[1] - 215, pointed(answers_r2[1])[1] + 45)
    # The count of a step, at the foot of what the camera frames: under it comes the offer to save the work, which
    # the film does not show.
    counted = of_dock(pointed(marks['counts'] + 0.1)[1] - 200, pointed(marks['counts'] + 0.1)[1] + 20)
    # Undo and Redo: their buttons at the foot of the dock, and the map that answers them.
    history = [win_w * 0.36, win_h * 0.36, win_w * 0.64, win_h * 0.64]

    # ------------------------------------------------------------------ the edit
    # Each piece: shot, source from, source to, seconds in the film, the moves of the camera [(seconds after the
    # piece starts, what it frames, seconds of travel)], the label under the picture (or None), its style.
    edit = [
        ('opening', marks['ask:r1'] - 0.2, marks['ask:r1'] - 0.2, 2.2, [(0.0, wide, 0.0)], None, None),
        ('hook', marks['ask:r1'], marks['sent:r1'] + 0.3, 4.6, [(0.0, typing, 0.9)], None, None),
        ('hook', marks['sent:r1'] + 0.3, marks['still:data'], 4.0, [(0.1, wide, 1.2)], None, None),
        ('before', marks['mode:menu'] - 0.9, marks['ask:r2'], 2.6, [(0.0, menu, 1.0)], 'ask', 'step'),
        ('before', marks['ask:r2'], marks['sent:r2'] + 0.3, 4.2, [(0.0, typing, 0.7)], 'ask', 'step'),
        ('before', marks['sent:r2'] + 0.3, answers_r2[0] + 0.5, 5.0, [(0.5, first_card, 0.9)], 'ask', 'step'),
        ('during', answers_r2[0] + 0.5, second_yes_until, 3.0, [(0.0, second_card, 0.6)], 'filters', 'step'),
        ('during', marks['counts'], marks['still:filtered'], 3.4, [(0.0, counted, 0.7), (1.7, wide, 1.0)],
         'counts', 'step'),
        ('after', marks['compare:on'] - 0.9, marks['compare:off'], 5.4, [(0.0, wide, 0.8)], 'compare', 'step'),
        ('after', marks['undo'] - 0.9, marks['still:undone'], 3.0, [(0.0, history, 0.8)], 'undo', 'step'),
        ('after', marks['redo'] - 0.9, marks['still:redone'], 2.8, [(0.0, history, 0.5)], 'redo', 'step'),
        ('proof', marks['still:proof'], marks['still:proof'], 3.6, [(0.0, wide, 1.0)], 'proof', 'result'),
        ('end', marks['still:proof'], marks['still:proof'], 3.8, [], None, None),
    ]
    pieces = []   # (film from, film to, source from, source to, shot, label, style)
    camera_events, clock = [], 0.0
    for shot, start, end, seconds, moves, caption, style in edit:
        seconds *= args.pace
        pieces.append((clock, clock + seconds, start, end, shot, caption, style))
        for after, rect, travel in moves:
            camera_events.append({'kind': 'camera', 't': clock + after * args.pace, 'rect': rect, 'dur': travel,
                                  'drift': 1.03})
        clock += seconds
    total = clock
    starts = [piece[0] for piece in pieces]

    def piece_at(moment):
        return pieces[max(0, min(len(pieces) - 1, bisect.bisect_right(starts, moment) - 1))]

    def source_time(moment):
        film_from, film_to, start, end, *_rest = piece_at(moment)
        return start + (end - start) * min(max((moment - film_from) / (film_to - film_from), 0.0), 1.0)

    def film_time(moment):
        """When a moment of the take is shown, or None when the edit cuts it out."""
        for film_from, film_to, start, end, *_rest in pieces:
            if end > start and start <= moment < end:
                return film_from + (moment - start) / (end - start) * (film_to - film_from)
        return None

    camera = svr.Camera(camera_events, Same, (win_w, win_h), (SAFE_TOP, SAFE_BOTTOM))
    shown = [dict(e, t=film_time(e['t'])) for e in pointer if film_time(e['t']) is not None]
    cursor = svr.Cursor(shown, Same)
    sprite, hotspot = svr.cursor_sprite(44)
    entry = (win_w * 0.55, win_h * 0.75)

    # ------------------------------------------------------------------ the labels
    title = label(words['title'], 34, INK + (215,), PAPER + (255,))
    stamp = label(words['rehearsal'], 24, RED + (255,), PAPER + (255,)) if rehearsal else None
    fast = label(words['fast'], 22, INK + (170,), PAPER + (255,))
    note = label(words['proof_note'], 32, INK + (225,), PAPER + (255,))
    captions = []   # (film from, film to, image, under the title when the camera is at the foot of the window)
    for film_from, film_to, _start, _end, _shot, caption, style in pieces:
        if caption is None:
            continue
        text = words[caption].format(**figures)
        if captions and captions[-1][4] == text:   # the same line goes on over the next piece
            captions[-1] = (captions[-1][0], film_to) + captions[-1][2:]
            continue
        if style == 'result':
            image = label(text, 64, ACCENT + (245,), INK + (255,))
        else:
            badge, _, rest = text.partition(' · ')
            image = label(rest, 52, INK + (228,), PAPER + (255,), badge=badge)
        captions.append((film_from, film_to, image, style != 'result', text))
    captions = [(a, b, image, top_allowed and camera.at_bottom(a, b), text) for a, b, image, top_allowed, text in captions]
    opening_until = pieces[0][1]

    cache = {}

    def raw(moment):
        index = max(0, min(len(times) - 1, bisect.bisect_right(times, moment) - 1))
        if index not in cache:
            cache.clear()
            cache[index] = Image.open(take / 'frames' / f'{index:06d}.jpg').convert('RGB')
        return cache[index]

    def end_card():
        frame = Image.new('RGB', (W, H), BG)
        draw = ImageDraw.Draw(frame)
        draw.text((150, 210), 'FilterMate', font=svr._font(svr.FONT_BOLD, 150), fill=PAPER)
        y = 440
        for index, line in enumerate(words['end']):
            strong = index in (0, 3)
            draw.text((156, y), line, font=svr._font(svr.FONT_BOLD if strong else svr.FONT, 66 if strong else 50),
                      fill=BLUE if index == 3 else PAPER)
            y += 124 if index in (0, 2) else 84
        draw.text((156, H - 110), words['credits'], font=svr._font(svr.FONT, 26), fill=(170, 190, 200))
        return frame.convert('RGBA')

    def compose(moment):
        film_from, film_to, start, end, shot, _caption, _style = piece_at(moment)
        if shot == 'end':
            frame = end_card()
        else:
            cx, cy, width = camera.at(moment)
            height = width / (W / H)
            box = (max((cx - width / 2) * dpr, 0.0), max((cy - height / 2) * dpr, 0.0),
                   min((cx + width / 2) * dpr, float(win_w * dpr)), min((cy + height / 2) * dpr, float(win_h * dpr)))
            frame = raw(source_time(moment)).resize((W, H), Image.Resampling.BICUBIC, box=box).convert('RGBA')
            zoom = W / (box[2] - box[0])
            for clicked, x, y in cursor.clicks:
                svr.draw_ripple(frame, (x * dpr - box[0]) * zoom, (y * dpr - box[1]) * zoom, moment - clicked)
            at = cursor.at(moment, entry)
            if at and at[2] > 0:
                frame.alpha_composite(faded(sprite, at[2]), (int((at[0] * dpr - box[0]) * zoom - hotspot[0]),
                                                             int((at[1] * dpr - box[1]) * zoom - hotspot[1])))
            if moment < opening_until + 0.5:   # the opening line, over the whole window, then it leaves
                alpha = min(1.0, (opening_until + 0.5 - moment) / 0.5)
                over = Image.new('RGBA', (W, H), (0, 0, 0, 0))
                draw = ImageDraw.Draw(over)
                draw.rectangle((0, 0, W, H), fill=BG + (int(150 * alpha),))
                face = svr._font(svr.FONT_BOLD, 96)
                widest = max(draw.textlength(line, font=face) for line in words['opening'])
                left, top = (W - widest) / 2, H / 2 - 140
                draw.rounded_rectangle((left - 70, top - 50, left + widest + 70, top + 290), radius=36,
                                       fill=BG + (int(240 * alpha),))
                for index, line in enumerate(words['opening']):
                    draw.text((left, top + index * 124), line, font=face,
                              fill=(PAPER if index == 0 else BLUE) + (int(255 * alpha),))
                frame.alpha_composite(over)
            else:
                frame.alpha_composite(faded(title, min(1.0, (moment - opening_until - 0.5) / 0.3)), (33, 27))
            rate = (end - start) / (film_to - film_from)
            if rate > 1.5:   # said while it happens: the wait is shortened
                frame.alpha_composite(fast, (W - fast.width - 33, H - fast.height - 27))
            for a, b, image, top, _text in captions:
                if a <= moment < b:
                    alpha = min((moment - a) / 0.3, (b - moment) / 0.3, 1.0)
                    rise = round((1 - svr.ease(min((moment - a) / 0.3, 1.0))) * 15)
                    where = (33, 27 + title.height + 12 - rise) if top else (
                        (W - image.width) // 2, H - image.height - 51 + rise)
                    frame.alpha_composite(faded(image, alpha), where)
                    if shot == 'proof':
                        frame.alpha_composite(faded(note, alpha), ((W - note.width) // 2, where[1] - note.height - 14))
        if stamp is not None:
            frame.alpha_composite(stamp, (W - stamp.width - 33, 27))
        return frame.convert('RGB')

    out = take.parent / 'final'
    out.mkdir(exist_ok=True)
    stem = f'trois-garde-fous-{lang}-16x9' + ('-repetition' if rehearsal else '')
    video = out / (stem + '.mp4')
    encode = subprocess.Popen(
        ['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
         '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000', '-shortest',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '96k',
         '-movflags', '+faststart', str(video)], stdin=subprocess.PIPE)
    count = round(total * FPS)
    thumbs = []
    cover_at = round(opening_until * 0.6 * FPS)   # the opening line over the whole window
    for n in range(count):
        frame = compose(n / FPS)
        encode.stdin.write(frame.tobytes())
        if n == cover_at:
            frame.save(out / (stem + '-couverture.jpg'), quality=93)
        if n % (count // 12) == 0 and len(thumbs) < 12:
            thumbs.append((n / FPS, frame.resize((480, 270), Image.Resampling.LANCZOS)))
    encode.stdin.close()
    assert encode.wait() == 0
    sheet = Image.new('RGB', (480 * 4 + 30, 290 * 3), (23, 31, 38))
    draw = ImageDraw.Draw(sheet)
    for index, (moment, image) in enumerate(thumbs):
        x, y = (index % 4) * 490, (index // 4) * 290
        sheet.paste(image, (x, y))
        draw.text((x + 8, y + 272), f'{moment:.1f} s', font=svr._font(svr.FONT, 14), fill=(240, 245, 247))
    sheet.save(out / (stem + '-planche.jpg'), quality=90)
    probe = json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration,size:stream=codec_name,width,height,r_frame_rate',
         '-of', 'json', str(video)], text=True))
    subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(video), '-f', 'null', '-'], check=True)
    edl = {'video': video.name, 'duration_s': round(total, 2), 'size': [W, H], 'language': lang,
           'rehearsal_model_played': rehearsal, 'sha256': hashlib.sha256(video.read_bytes()).hexdigest(),
           'shots': [{'shot': shot, 'from_s': round(a, 2), 'to_s': round(b, 2), 'source_from_s': round(c, 2),
                      'source_to_s': round(d, 2), 'speed': round((d - c) / (b - a), 1),
                      'label': words[caption].format(**figures) if caption else None}
                     for a, b, c, d, shot, caption, _style in pieces],
           'opening': words['opening'], 'pace': args.pace,
           'counts': proof, 'independent_recount': {k: v for k, v in verified.items() if not k.startswith('only_')},
           'cards': json.loads((take / 'r2-observed.json').read_text())['cards'],
           'probe': probe, 'full_decode_check': 'passed', 'audio': 'silent track (no narrator, no music yet)',
           'publication': 'none'}
    (out / (stem + '.edl.json')).write_text(json.dumps(edl, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'video': str(video), 'duration_s': probe['format']['duration'], 'rehearsal': rehearsal}))


if __name__ == '__main__':
    main()
