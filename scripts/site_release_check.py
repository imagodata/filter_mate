"""Say what still keeps the site from being published.

Three marks hold a page back, and each is searched in website/*.html:

- ``data-draft``: a page that is not validated (an offer to confirm, a legal text to complete and have reviewed);
- ``data-provisional``: a figure estimated, not yet measured on real projects;
- ``data-todo``: a blank to fill (a company name, an address, a clause).

Exit 1 while any is left. Run it before publishing the site; ops/deploy_site.sh of the Cloud server refuses such a
site too.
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


def main():
    left = pending()
    for page, mark, count in left:
        print(f'{page}: {count} × {mark} ({MARKS[mark]})')
    if left:
        print(f'Not ready to publish: {len({page for page, _, _ in left})} page(s) hold a mark.')
        return 1
    print('Nothing holds the site back.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
