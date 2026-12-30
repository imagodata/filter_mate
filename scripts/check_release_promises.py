#!/usr/bin/env python3
"""What the texts of a release promise, against what FilterMate Cloud says it offers.

The service describes itself at ``/.well-known/filtermate-agent``: ``trial_units``, ``speech`` (dictation),
``sales_open`` (absent: not known), ``plans`` (units and price excluding tax). ``metadata.txt``, ``README.md``, the
release notes and the pages of the site in English and French must not promise, firmly, what it contradicts or does not
confirm: a trial, dictation by FilterMate Cloud, a plan at a price, a number of units. A sentence that says « when the
service offers it » promises nothing.

With ``--url``, the contact form the pages lead to (``/contact`` of the service) must answer too: a site published before
the service that has it leads nowhere.

    python3 scripts/check_release_promises.py --url https://filtermate.cloud
    python3 scripts/check_release_promises.py --descriptor descriptor.json
    python3 scripts/check_release_promises.py --url https://filtermate.cloud --site build/site    # the site to publish

It reads files and that public document, sends nothing. Exit status: 0 when every firm promise is confirmed, 1 otherwise,
also when the descriptor cannot be read. The translated home pages are not read: they come from index.html.
"""
from __future__ import annotations

import argparse
import configparser
import html
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DISCOVERY = "/.well-known/filtermate-agent"
CONTACT = "/contact"
SERVICE = "https://filtermate.cloud"  # as the pages write it
PAGES = ("index", "cloud", "guide", "upgrade-{series}")
OTHER_PAGES = ("terms.html", "cgv.fr.html")

TRIAL = re.compile(
    r"\bfree trial\b|\btrial (?:credit|of \d+)|\b\d+[- ]day (?:free )?trial\b|\b(?:comes|starts?) with (?:a )?(?:free )?trial\b"
    r"|\btry (?:it )?(?:for )?free\b|\bfree for \d+ days\b"
    r"|crédit d[’']essai|essai (?:gratuit|offert|de \d+ jours)|\d+ jours d[’']essai|essayez gratuitement", re.I)
DICTATION = re.compile(r"\bdictation\b|\byou can dictate\b|\bwhisper\b|\bdictée\b|\bvous pouvez dicter\b|\btranscription\b", re.I)
CLOUD = re.compile(r"FilterMate Cloud|\bCloud account\b|\bcompte Cloud\b", re.I)  # not « point cloud »
WHEN_OFFERED = re.compile(
    r"\bwhen (?:the service (?:offers|has)|offered|a trial is offered)|\bif the service offers"
    r"|(?:quand|lorsque|si) le service (?:l[’']|(?:le|en) )?(?:offre|propose|ouvre)", re.I)
NONE_OFFERED = re.compile(r"\bno (?:free )?trial\b|pas (?:encore )?d[’']essai|aucun essai", re.I)
WHEN_SOLD = re.compile(r"\b(?:when|once) (?:the )?sales (?:are )?open|\bwhen plans are on sale"
                       r"|(?:quand|lorsque) les (?:ventes|formules) (?:sont|seront) (?:ouvertes|en vente)"
                       r"|à l[’']ouverture des ventes", re.I)
MONTHLY = re.compile(r"per month|a month\b|/ ?month|monthly|par mois|/ ?mois", re.I)
# The tax said after a price: with it, the price is not the one the service gives, and is not compared.
TAX = re.compile(r"(toutes taxes comprises|\bTTC\b|\bincluding tax\b|\bincl\. VAT)|\bHT\b|\bhors taxes\b|\bexcl\. VAT|\bexcluding tax\b", re.I)
PRICE = re.compile(r"€\s?(\d+(?:[.,]\d{1,2})?)|(\d+(?:[.,]\d{1,2})?)\s?€")
UNITS = re.compile(r"(?<![\d.,])(\d{1,3}(?:[,\u00a0\u202f ]\d{3})+|\d+(?:[.,]\d+)?)\s+(?:AI usage )?(?:units\b|unités(?!\w))", re.I)
# « excl. VAT » ends no sentence.
SENTENCE = re.compile(r"(?<=[.!?])(?<!excl\.)(?<!incl\.)\s+(?![a-z0-9])")
# What a page is cut at; a heading names the plan of the lines under it, until the next heading or card.
BLOCK = re.compile(r"</?(?:p|li|tr|div|ul|ol|table|section|article|summary|details|title|br)\b[^>]*>", re.I)


def page_blocks(source: str):
    """``(heading_or_None, text)`` of an HTML page, in order; the descriptions search engines show among them."""
    for said in re.findall(r'<meta (?:name="description"|property="og:description") content="([^"]*)"', source):
        yield None, html.unescape(said)
    source = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1>", " ", source, flags=re.S | re.I)
    source = re.sub(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]>", "\n\n\x01\\1\n\n", source, flags=re.S | re.I)
    source = re.sub(r"</?article\b[^>]*>", "\n\n\x01\n\n", source, flags=re.I)
    source = BLOCK.sub("\n\n", source)
    heading = None
    for block in re.split(r"\n\s*\n", source):
        text = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", block)).split())
        if block.strip().startswith("\x01"):
            heading = text.lstrip("\x01").strip() or None
        elif text:
            yield heading, text


def plain_blocks(source: str):
    """The same for Markdown and metadata.txt: paragraphs, list items and table rows, their wrapped lines joined."""
    heading, held = None, []
    source = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", source)
    source = re.sub(r"<!--.*?-->|<[^<>\n]+>|[*`]", " ", source, flags=re.S)
    for line in source.splitlines() + [""]:
        line = line.strip()
        if not line or re.match(r"#|\||[-+] |\d+\. ", line):
            if held:
                yield heading, " ".join(" ".join(held).split())
            held = []
            if line.startswith("#"):
                heading = line.lstrip("# ")
                continue
        if line:
            held.append(line)


def release_files(root: Path, site: Path) -> list:
    """The files read, those that must be there first. ``site``: the directory of the pages."""
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read_string((root / "metadata.txt").read_text(encoding="utf-8"))
    number = metadata.get("general", "version").strip()
    series = ".".join(number.split(".")[:2])
    needed = [root / "metadata.txt", root / "README.md", root / "docs" / "releases" / f"{number}.md",
              site / "cloud.html", site / "cloud.fr.html",
              site / "index.html", site / "index.fr.html"]
    absent = [_said(path, root) for path in needed if not path.is_file()]
    if absent:
        raise ValueError(f"missing: {', '.join(absent)}")
    others = [site / (page.format(series=series) + suffix) for page in PAGES for suffix in (".html", ".fr.html")]
    others += [site / name for name in OTHER_PAGES]
    return needed + [path for path in others if path.is_file() and path not in needed]


def _said(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if root in path.parents else path.as_posix()


def problems_of(sentence: str, heading, descriptor: dict):
    """What one sentence promises and the descriptor does not confirm."""
    if sentence.rstrip().endswith("?"):
        return
    offered = not WHEN_OFFERED.search(sentence) and not NONE_OFFERED.search(sentence)
    if offered and TRIAL.search(sentence):
        units = descriptor.get("trial_units")
        if not (type(units) in (int, float) and units > 0):
            yield f"promises a trial, the service says trial_units: {json.dumps(units)}"
    if offered and DICTATION.search(sentence) and CLOUD.search(sentence) and descriptor.get("speech") is not True:
        yield f"promises dictation by FilterMate Cloud, the service says speech: {json.dumps(descriptor.get('speech'))}"
    plans = {str(plan.get("name")): plan for plan in descriptor.get("plans") or [] if isinstance(plan, dict)}

    def plan_at(position):
        """The plan a figure at ``position`` speaks of: the last named before it, else the one of the heading."""
        named = re.findall(r"\b(Essentiel|Pro)\b", sentence[:position])
        return named[-1] if named else (heading if heading in ("Essentiel", "Pro") else None)

    def wrong(figure, field, value, name, unit):
        if name:
            said = plans.get(name, {}).get(field)
            if said != value:
                yield f"says {figure} for {name}, the service says {json.dumps(said)} {unit}"
        elif value not in [plan.get(field) for plan in plans.values()]:
            yield f"says {figure}, no plan of the service has it"

    if MONTHLY.search(sentence):
        priced = False
        for match in PRICE.finditer(sentence):
            priced = True
            tax = TAX.search(sentence, match.end())
            if tax and tax.group(1):
                continue
            cents = round(float((match.group(1) or match.group(2)).replace(",", ".")) * 100)
            yield from wrong(match.group(0).strip(), "monthly_eur_cents_ex_tax", cents, plan_at(match.start()), "cents")
        if priced and not WHEN_SOLD.search(sentence) and descriptor.get("sales_open") is not True:
            yield f"sells a plan at a price, the service says sales_open: {json.dumps(descriptor.get('sales_open'))}"
    for match in UNITS.finditer(sentence):
        figure, name = match.group(1), plan_at(match.start())
        if name or MONTHLY.match(sentence[match.end():].lstrip()) or re.match(r"\s*(?:a|each) month", sentence[match.end():]):
            digits = re.sub(r"[,.\u00a0\u202f ](?=\d{3}\b)", "", figure).replace(",", ".")
            yield from wrong(f"{figure} units", "units", float(digits), name, "units")


def promises(root: Path, descriptor: dict, site: Path = None) -> list:
    """``file: what is wrong: « sentence »`` for each firm promise the descriptor does not confirm."""
    found = []
    for path in release_files(root, site or root / "website"):
        source = path.read_text(encoding="utf-8")
        blocks = page_blocks(source) if path.suffix == ".html" else plain_blocks(source)
        for heading, block in blocks:
            for sentence in SENTENCE.split(block):
                found += [f"{_said(path, root)}: {problem}: « {sentence} »"
                          for problem in problems_of(sentence, heading, descriptor)]
    return list(dict.fromkeys(found))


def _opened(url: str, path: str):
    """``path`` of the service at ``url`` (its address, or that of its document)."""
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")):
        raise ValueError("the service is read over https only")
    request = urllib.request.Request(url.rstrip("/").removesuffix(DISCOVERY) + path, headers={"User-Agent": "filtermate-release-check"})
    return urllib.request.urlopen(request, timeout=20)  # nosec B310 - scheme checked above


def read_descriptor(url: str) -> dict:
    """What the service at ``url`` says of itself."""
    with _opened(url, DISCOVERY) as answer:
        return json.load(answer)


def unanswered(url: str, site: Path) -> list:
    """The contact form, when a page of ``site`` leads to it and the service at ``url`` does not have it."""
    leading = [path.name for path in sorted(site.glob("*.html")) if SERVICE + CONTACT in path.read_text(encoding="utf-8")]
    if not leading:
        return []
    try:
        _opened(url, CONTACT).close()
    except urllib.error.HTTPError as exc:
        return [f"{len(leading)} page(s) lead to {SERVICE}{CONTACT}, which answers {exc.code}: deploy the service that has "
                "this form before the site"]
    return []


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--descriptor", type=Path, help="the document of the service, saved")
    source.add_argument("--url", help="the address of the service")
    parser.add_argument("--root", type=Path, default=ROOT, help="the tree read")
    parser.add_argument("--site", type=Path, help="the pages read (website/ of the tree): the site "
                        "scripts/build_release_site.py made")
    args = parser.parse_args(argv)
    try:
        descriptor = (json.loads(args.descriptor.read_text(encoding="utf-8")) if args.descriptor
                      else read_descriptor(args.url))
        if not isinstance(descriptor, dict):
            raise ValueError("the descriptor is not an object")
        found = promises(args.root, descriptor, args.site)
        if args.url:
            found += unanswered(args.url, args.site or args.root / "website")
    except (OSError, ValueError, configparser.Error) as exc:
        print(f"NOT CHECKED: {exc}")
        return 1
    print("FilterMate Cloud says: " + ", ".join(
        f"{name}={json.dumps(descriptor.get(name))}" for name in ("trial_units", "speech", "sales_open")))
    for problem in found:
        print(f"NOT KEPT: {problem}")
    print(f"{len(found)} promise(s) the service does not confirm" if found else "Every firm promise is confirmed")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
