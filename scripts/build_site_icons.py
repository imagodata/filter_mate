"""Write the icon files of the site from its vector icon.

website/assets/filtermate-icon.svg is the source. This script renders it with a
headless Chromium and writes, in website/:

    favicon.ico           16, 32 and 48 px
    favicon.png           192 px
    apple-touch-icon.png  180 px, the icon at 164 px on a white square (iOS shows no transparency)
    logo.png              400 px, for the pages and tools that still link it

Run after changing the SVG: python3 scripts/build_site_icons.py [--chromium <path>]
The icon of the plugin (icon.png, at the root) is not written here.
"""
import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

SITE = Path(__file__).resolve().parents[1] / 'website'
SOURCE = SITE / 'assets/filtermate-icon.svg'


def find_chromium():
    """A headless shell first (it takes a window of 16 px), then a full browser of the PATH."""
    if shutil.which('chrome-headless-shell'):
        return shutil.which('chrome-headless-shell')
    cached = sorted(Path.home().glob('.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell'),
                    key=lambda path: int(path.parts[-3].rsplit('-', 1)[-1]))
    if cached:
        return str(cached[-1])
    for name in ('chromium', 'chromium-browser', 'google-chrome', 'msedge'):
        if shutil.which(name):
            return shutil.which(name)
    raise SystemExit('No Chromium found: pass --chromium <path>')


def render(chromium, size, folder):
    """The SVG at size × size, on a transparent ground."""
    page = folder / f'icon-{size}.html'
    page.write_text('<!doctype html><html><body style="margin:0;background:transparent">'
                    f'<img src="{SOURCE.as_uri()}" width="{size}" height="{size}" style="display:block"></body></html>',
                    encoding='utf-8')
    shot = folder / f'icon-{size}.png'
    done = subprocess.run([chromium, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
                           '--force-device-scale-factor=1', '--default-background-color=00000000',
                           f'--user-data-dir={folder / "profile"}', f'--window-size={size},{size}',
                           f'--screenshot={shot}', page.as_uri()],
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=120)
    if done.returncode or not shot.is_file():
        # a browser that cannot read the temporary folder (a snap, a sandbox) says so here
        raise SystemExit(f'{chromium} wrote no capture at {size} px:\n{done.stderr[-2000:]}')
    image = Image.open(shot).convert('RGBA')
    if image.size != (size, size):
        raise SystemExit(f'Expected {size} px, got {image.size}: this browser does not take so small a window')
    return image


def build(chromium):
    folder = Path(tempfile.mkdtemp())
    try:
        icon = {size: render(chromium, size, folder) for size in (16, 32, 48, 164, 192, 400)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # the profile of the browser may still be closing
    icon[48].save(SITE / 'favicon.ico', format='ICO', sizes=[(16, 16), (32, 32), (48, 48)],
                  append_images=[icon[16], icon[32]])
    icon[192].save(SITE / 'favicon.png', optimize=True)
    icon[400].save(SITE / 'logo.png', optimize=True)
    touch = Image.new('RGBA', (180, 180), 'white')
    touch.alpha_composite(icon[164], (8, 8))
    touch.convert('RGB').save(SITE / 'apple-touch-icon.png', optimize=True)
    print('Wrote favicon.ico (16, 32, 48), favicon.png (192), apple-touch-icon.png (180), logo.png (400).')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--chromium', help='path of a Chromium, Chrome or Edge that runs headless')
    build(parser.parse_args().chromium or find_chromium())
