"""Say what still keeps the site from being published.

Three marks hold a page back, and each is searched in website/*.html:

- ``data-draft``: a page that is not validated (an offer to confirm, a legal text to complete and have reviewed);
- ``data-provisional``: a figure estimated, not yet measured on real projects;
- ``data-todo``: a blank to fill (a company name, an address, a clause).

A page that holds none of them any more is one to be found: it must have left ``noindex`` and be in sitemap.xml.

Exit 1 while any is left, or while a ready page is still hidden. The site to publish is the one build_release_site.py
makes, which fills the blanks from a sheet or leaves a draft out, and checks what it wrote with this; ops/deploy_site.sh of
the Cloud server refuses a marked site too.
"""
import re
import sys
from pathlib import Path

WEBSITE = Path(__file__).resolve().parents[1] / 'website'
MARKS = {'data-draft': 'draft page', 'data-provisional': 'figure not measured yet', 'data-todo': 'blank to fill'}


def pending(root=WEBSITE):
    """[(page, mark, count)] for every mark left in the pages of ``root``, by page then mark."""
    found = []
    for page in sorted(Path(root).glob('*.html')):
        source = page.read_text(encoding='utf-8')
        for mark in MARKS:
            count = len(re.findall(r'<[^<>]*\s' + mark + r'(?=[\s=>])', source))
            if count:
                found.append((page.name, mark, count))
    return found


def hidden(root=WEBSITE):
    """[(page, why)] for the pages without any mark that search engines are still kept from."""
    root = Path(root)
    sitemap = root / 'sitemap.xml'
    listed = sitemap.read_text(encoding='utf-8') if sitemap.is_file() else ''
    marked = {page for page, _, _ in pending(root)}
    found = []
    for page in sorted(root.glob('*.html')):
        if page.name in marked:
            continue
        if re.search(r'<meta\s+name="robots"\s+content="[^"]*noindex', page.read_text(encoding='utf-8')):
            found.append((page.name, 'still says noindex'))
        address = '' if page.name == 'index.html' else page.name
        if not re.search(r'<loc>https://[^/<]+/' + re.escape(address) + '</loc>', listed):
            found.append((page.name, 'is not in sitemap.xml'))
    return found


def main():
    left = pending()
    for page, mark, count in left:
        print(f'{page}: {count} × {mark} ({MARKS[mark]})')
    kept = hidden()
    for page, why in kept:
        print(f'{page}: no mark left, but it {why}')
    if left:
        print(f'Not to publish as it is: {len({page for page, _, _ in left})} page(s) hold a mark. '
              'scripts/build_release_site.py makes the site to publish.')
    if left or kept:
        return 1
    print('Nothing holds the site back.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
