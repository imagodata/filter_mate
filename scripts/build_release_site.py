#!/usr/bin/env python3
"""The site to publish, made from website/ and from one sheet of values.

website/ keeps the legal pages as drafts: what only the publisher knows (names, addresses, durations, the clauses a lawyer
validates) is a blank there, ``<mark data-todo="key">``. This fills the blanks from a sheet, in both languages at once,
into a new directory, and leaves website/ as it is:

    cp scripts/release_site.example.ini ~/.config/filtermate/release-site.ini    # once, then fill it in
    python3 scripts/build_release_site.py --out build/site
    python3 scripts/build_release_site.py --server-lines    # the settings of the service that make the pages true

- A page becomes public once every blank has its value **and** the sheet holds the date it was reviewed on: its banner and
  its ``noindex`` go, and it joins the sitemap. A page that is not ready stops the build, unless the sheet names it in
  ``leave_out``: it is then left out, with every element that leads to it (``data-only="<the page>"``).
- ``data-only="sales-closed"`` or ``"sales-open"`` is kept or dropped with ``sales`` of the sheet, ``"vat-charged"`` or
  ``"vat-none"`` with the VAT number of the publisher.
- Every page leads to the legal notice and to the privacy policy, when they are published.
- An email address of the sheet is written « name (at) domain (dot) org »: anyone can read it, robots do not gather it,
  and a click makes a link of it (assets/fm.js). A page that prints one in clear stops the build: the contact form of the
  service (https://filtermate.cloud/contact) takes its place.

Exit status: 0 when the directory can be published (ops/deploy_site.sh of the service), 1 otherwise, with what is missing.
It reads files and writes ``--out``, which must not exist or be empty. It sends nothing.
"""
from __future__ import annotations

import argparse
import configparser
import datetime
import html
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_release_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHEET = Path("~/.config/filtermate/release-site.ini")
SITE = "https://www.filtermate.cloud/"
# The drafts, each with the line of [reviewed] that lets it out. The first of a pair is the French page.
LEGAL = (("mentions-legales.fr.html", "legal-notice.html"), ("confidentialite.fr.html", "privacy.html"))
TERMS = ("cgv.fr.html", "terms.html")
DRAFTS = {"legal": [page for pair in LEGAL for page in pair], "terms": list(TERMS), "teams": ["equipes.fr.html", "teams.html"]}
FOOTERS = {"fr": (("mentions-legales.fr.html", "Mentions légales"), ("confidentialite.fr.html", "Confidentialité")),
           "en": (("legal-notice.html", "Legal notice"), ("privacy.html", "Privacy"))}
# The durations of the service: the setting of each, and the least it accepts (LEAST_DAYS of its config.py).
DURATIONS = {"calls_days": ("KEEP_CALLS_DAYS", 91), "trial_addresses_days": ("KEEP_TRIAL_ADDRESSES_DAYS", 30),
             "periods_days": ("KEEP_PERIODS_DAYS", 91), "closed_accounts_days": ("KEEP_CLOSED_ACCOUNTS_DAYS", 365),
             "stripe_events_days": ("KEEP_STRIPE_EVENTS_DAYS", 30), "unconfirmed_days": ("KEEP_UNCONFIRMED_DAYS", 1)}
MONTHS = {"fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split(),
          "en": "January February March April May June July August September October November December".split()}
PRICES = (9, 29)  # euros a month excluding tax: Essentiel, Pro
LEFTOVER = re.compile(r"\bTODO\b|\bXXX|à compléter|to be completed|^\[.*\]$|\s#", re.I)  # a blank filled with a blank
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NONE = object()  # a blank with nothing to say: it goes, with its paragraph when it was alone there


class Missing(Exception):
    """A value the sheet does not give: « section.key »."""


class Sheet:
    """The values of the sheet. ``asked``: every value a page needed and did not find, with those pages."""

    def __init__(self, path):
        self.read = configparser.ConfigParser(interpolation=None)
        with open(path, encoding="utf-8") as handle:
            self.read.read_file(handle)

    def optional(self, section, key):
        return " ".join(self.read.get(section, key, fallback="").split())

    def get(self, section, key):
        value = self.optional(section, key)
        if not value:
            raise Missing(f"{section}.{key}")
        if LEFTOVER.search(value):
            raise ValueError(f"{section}.{key} still holds a note rather than its value: {value[:60]}")
        return value

    def shaped(self, section, key, pattern, said):
        value = self.get(section, key)
        if not re.fullmatch(pattern, value):
            raise ValueError(f"{section}.{key} is {said}")
        return value

    def email(self, key):
        return self.shaped("publisher", key, r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "an email address")

    @property
    def vat(self):
        """The VAT number, or None for a publisher who charges none."""
        value = self.shaped("publisher", "vat", r"(?i:none)|[A-Z]{2} ?[0-9A-Z ]{8,16}", "a VAT number, or: none")
        return None if value.lower() == "none" else value

    def choice(self, section, key, values):
        value = self.get(section, key).lower()
        if value not in values:
            raise ValueError(f"{section}.{key} is one of: {', '.join(values)}")
        return value

    def days(self, section, key, least=1):
        value = self.get(section, key)
        if not value.isdigit() or int(value) < least:
            raise ValueError(f"{section}.{key} is a number of days, {least} at least")
        return int(value)

    def date(self, section, key):
        """The date of a review, or None: a page nobody reviewed is not published."""
        value = self.optional(section, key)
        try:
            day = datetime.date.fromisoformat(value) if value else None
        except ValueError:
            raise ValueError(f"{section}.{key} is a date written 2027-01-31") from None
        if day and day > datetime.date.today():
            raise ValueError(f"{section}.{key} is still to come: a page is published once it was read")
        return day

    @property
    def left_out(self):
        names = {name.strip() for name in self.optional("site", "leave_out").split(",")} - {""}
        if names - set(DRAFTS):
            raise ValueError(f"site.leave_out names only: {', '.join(DRAFTS)}")
        return names


def lasting(days, lang):
    """« 3 ans », « 400 jours »: whole years are said in years."""
    years = round(days / 365.25)
    if years and abs(days - 365.25 * years) < 1:
        return f"{years} " + ({"fr": "an", "en": "year"}[lang] + ("s" if years > 1 else ""))
    return f"{days} " + {"fr": "jour", "en": "day"}[lang] + ("s" if days > 1 else "")


def money(euros, lang):
    return f"{euros:.2f} €".replace(".", ",") if lang == "fr" else f"€{euros:.2f}"


def filled(key, sheet, lang):
    """The text of one blank, NONE when it has nothing to say. Raises Missing."""
    fr = lang == "fr"

    def both(section, name):  # a value said in each language
        return sheet.get(section, f"{name}_{lang}")

    if key == "publisher":
        said = any(sheet.optional("publisher", f"legal_form_{one}") for one in ("fr", "en"))
        form = both("publisher", "legal_form") if said else ""
        return sheet.get("publisher", "name") + (f", {form}" if form else "")
    if key == "publisher_name":
        return sheet.get("publisher", "name")
    if key == "publisher_address":
        return sheet.get("publisher", "address")
    if key == "publisher_phone":
        return sheet.shaped("publisher", "phone", r"\+?[\d ().-]{8,}", "a telephone number")
    if key == "registration":
        return both("publisher", "registration")
    if key == "vat":
        number = sheet.vat
        if not number:
            return ("TVA non applicable, article 293 B du code général des impôts." if fr else
                    "VAT not applicable, article 293 B of the French tax code.")
        return f"Numéro de TVA intracommunautaire : {number}." if fr else f"Intra-Community VAT number: {number}."
    if key == "director":
        return sheet.get("publisher", "director")
    if key == "contact_email":
        return sheet.email("contact_email")
    if key == "data_email":
        return sheet.email("data_email" if sheet.optional("publisher", "data_email") else "contact_email")
    if key == "controller":
        return f"{sheet.get('publisher', 'name')}, {sheet.get('publisher', 'address')}"
    if key == "contact_address":
        return ", ".join(sheet.get("publisher", name) for name in ("contact_email", "name", "address"))
    if key == "host":
        return (f"{sheet.get('host', 'name')}, {sheet.get('host', 'address')}"
                + (", téléphone " if fr else ", telephone ") + sheet.shaped("host", "phone", r"\+?[\d ().-]{8,}", "a telephone number"))
    if key == "server_country":
        return both("host", "country")
    if key == "prevails":
        return NONE if fr else {"fr": "The French version prevails.", "en": "The English version prevails."}[
            sheet.choice("site", "prevails", ("fr", "en"))]
    if key in ("dictation", "captcha", "social"):
        if sheet.choice("service", key, ("yes", "no")) == "no":
            return NONE
        return both("service", key)
    if key == "logs":
        if sheet.get("durations", "logs_days").lower() == "size":
            return NONE  # the sentence before it says what bounds them
        said = lasting(sheet.days("durations", "logs_days"), lang)
        return f"Au plus {said}." if fr else f"{said} at most."
    if key == "backups":
        ours = lasting(max(sheet.days("durations", "server_backups_days"), sheet.days("durations", "outside_backups_days")), lang)
        host = lasting(sheet.days("durations", "host_backups_days"), lang)
        return (f"À chaque nouvelle copie, celles de plus de {ours} sont effacées ; la plus récente est toujours gardée. Les "
                f"sauvegardes de l’hébergeur remontent à {host} au plus." if fr else
                f"With each new copy, those older than {ours} are erased; the latest one is always kept. The backups of the "
                f"hosting company go back {host} at most.")
    if key == "unconfirmed":
        said = lasting(sheet.days("durations", "unconfirmed_days"), lang)
        return (f"Une inscription jamais confirmée est effacée au bout de {said}, ou un peu plus tard si vous avez redemandé "
                "l’e-mail de confirmation pendant les derniers jours." if fr else
                f"A sign-up that was never confirmed is erased after {said}, or a little later if you asked for the "
                "confirmation email again during the last days.")
    if key == "durations":
        calls, trial, periods, closed, events = (
            lasting(sheet.days("durations", name, DURATIONS[name][1]), lang) for name in
            ("calls_days", "trial_addresses_days", "periods_days", "closed_accounts_days", "stripe_events_days"))
        if fr:
            return (f"Décompte de vos appels : {calls}. Périodes payées ou offertes : {periods} après leur fin ; l’essai et "
                    f"la dernière période payée sont gardés avec le compte. Empreinte de l’adresse de l’essai : {trial}. Ce qui reste d’un compte "
                    f"fermé (sa référence et ses identifiants chez Stripe) : {closed} après la fermeture. Identifiants des "
                    f"événements reçus de Stripe : {events}.")
        return (f"Count of your calls: {calls}. Paid and free periods: {periods} after they end; the trial and the last "
                f"paid period are kept with the account. Fingerprint of the address of the trial: {trial}. What remains of a closed account (its "
                f"reference and its identifiers at Stripe): {closed} after it is closed. Identifiers of the events received from "
                f"Stripe: {events}.")
    if key == "tax_included":
        if not sheet.vat:
            return NONE  # the sentence before it says so (vat-none)
        rate = sheet.shaped("terms", "tax_percent", r"\d{1,2}(\.\d{1,2})?", "a rate in percent: 20, 5.5")
        small, large = (money(price * (1 + float(rate) / 100), lang) for price in PRICES)
        later = sheet.choice("site", "sales", ("open", "closed")) == "closed"
        if fr:
            return (("À l’ouverture des ventes, p" if later else "P") + "our un client en France, avec une TVA de "
                    f"{rate.replace('.', ',')} % : {small} et {large} toutes taxes comprises par mois.")
        return (("Once sales open, f" if later else "F") + f"or a customer in France, with VAT at {rate}%: {small} and {large} "
                "per month including tax.")
    if key == "jurisdiction":
        text = both("terms", key)
        if "{mediator}" not in text:
            raise ValueError(f"terms.{key}_{lang} must hold {{mediator}}, where the mediator is named")
        return text.replace("{mediator}", ", ".join(sheet.get("terms", f"mediator_{said}") for said in ("name", "address", "site")))
    if key in ("termination_notice", "withdrawal", "compensation", "liability", "changes_notice"):
        return both("terms", key)
    raise ValueError(f"no blank is called {key!r}")


def written(text, lang):
    """A value as the page writes it: no markup of its own, and no address a robot can gather."""
    at, dot = (" (arobase) ", " (point) ") if lang == "fr" else (" (at) ", " (dot) ")
    return ADDRESS.sub(lambda m: f'<span class="fm-mail">{m[0].replace(".", dot).replace("@", at)}</span>',
                       html.escape(text, quote=False))


def without(source, keep):
    """``source`` with each element that has ``data-only`` freed of that attribute, or gone when ``keep`` says no."""
    while True:
        opening = re.search(r'<(\w+)\b[^<>]*?(\sdata-only="([^"]*)")[^<>]*>', source)
        if not opening:
            return source
        if keep(opening[3]):
            source = source[:opening.start(2)] + source[opening.end(2):]
            continue
        depth = 0
        for tag in re.finditer(rf"<(/?){opening[1]}\b[^<>]*>", source[opening.start():]):
            depth += -1 if tag[1] else 1
            if depth == 0:
                source = source[:opening.start()] + source[opening.start() + tag.end():]
                break
        else:
            raise ValueError(f"<{opening[1]} data-only=\"{opening[3]}\"> is never closed")


def language(source):
    return "fr" if re.search(r'<html[^>]*\slang="fr"', source) else "en"


def complete(source, sheet, reviewed, review):
    """``(page, [what is missing])``: the draft ``source`` with its blanks filled. ``review``: how a missing date is called."""
    lang, missing = language(source), []

    def blank(match):
        try:
            value = filled(match[1], sheet, lang)
        except Missing as absent:
            missing.append(str(absent))
            return match[0]
        return "" if value is NONE else written(value, lang)

    source = re.sub(r'<mark data-todo="(\w+)">.*?</mark>', blank, source, flags=re.S)
    source = re.sub(r"\n\s*<p>\s*</p>", "", source)
    source = re.sub(r"[ \t]+</p>", "</p>", source)
    if reviewed is None:
        missing.append(review)
        return source, missing
    day = str(reviewed.day) if lang == "en" or reviewed.day > 1 else "1er"
    version = f"{'Version du' if lang == 'fr' else 'Version of'} {day} {MONTHS[lang][reviewed.month - 1]} {reviewed.year}."
    translated = re.search(r'data-draft>.*?(It translates the .*?</a>\.)(.*?)</p>', source, re.S)
    if translated:
        version += f" {translated[1]}{translated[2].rstrip()}"
    source, count = re.subn(r'<p class="draft-banner" data-draft>.*?</p>', lambda _: f"<p>{version}</p>", source, flags=re.S)
    source = re.sub(r'\n\s*<meta name="robots" content="noindex">', "", source)
    if count != 1:
        missing.append("a banner to take off")
    return source, missing


def links_to(source, pages, lang):
    """``source`` with the legal pages at its foot, when its own foot does not have them all."""
    named = [(page, label) for page, label in FOOTERS[lang] if page in pages and f'href="{page}"' not in source.split("<footer")[-1]]
    if not named or "</footer>" not in source:
        return source
    said = re.search(r'<html[^>]*\slang="([\w-]+)"', source)
    other = "" if said and said[1] == lang else f' hreflang="{lang}" lang="{lang}"'
    foot = " ".join(f'<a href="{page}"{other}>{label}</a>.' for page, label in named)
    return source.replace("</footer>", f'    <div class="footer-inner footer-note"><p>{foot}</p></div>\n</footer>', 1)


def build(sheet, out, website=ROOT / "website"):
    """Writes the site into ``out``. Returns what keeps it from being published: ``[]`` when nothing does."""
    website, out = Path(website), Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty: name a new directory")
    sales = sheet.choice("site", "sales", ("open", "closed"))
    away = {page for name in sheet.left_out for page in DRAFTS[name]}
    problems = []
    if sales == "open" and "terms" in sheet.left_out:
        problems.append("site.sales is open and the terms of sale are left out")
    if sales == "closed" and "teams" not in sheet.left_out:
        problems.append("the pages for teams offer invoices for several plans: leave them out while site.sales is closed")
    # Without the legal pages the VAT number may still be unknown: prices are then said without tax, as the service says them.
    vat = "vat-none" if sheet.optional("publisher", "vat") and not sheet.vat else "vat-charged"
    durations(sheet)
    pages = {path.name: path.read_text(encoding="utf-8") for path in sorted(website.glob("*.html")) if path.name not in away}
    there = set(pages)

    def keep(only):
        return only in (f"sales-{sales}", vat) or only in there

    new, waiting = [], {}
    for group, names in DRAFTS.items():
        reviewed = sheet.date("reviewed", group)
        for name in names:
            if name in pages and "data-draft" in pages[name]:
                pages[name], missing = complete(pages[name], sheet, reviewed, f"reviewed.{group}, the date they were read and approved")
                for what in missing:
                    waiting.setdefault(what, []).append(name)
                new.append(name)
    problems += [f"{what}, for {', '.join(dict.fromkeys(names))}" for what, names in waiting.items()]
    for name, source in pages.items():
        pages[name] = links_to(without(source, keep), there, language(source))
        problems += [f"{name}: prints an email address, which robots gather: lead to the contact form instead"
                     for _ in ADDRESS.findall(pages[name])[:1]]
        for target in re.findall(r'href="([^"#?:]+\.html)[#?"]', pages[name]):
            if target not in there:
                problems.append(f"{name}: leads to {target}, which is not in the site")

    shutil.copytree(website, out, dirs_exist_ok=True, ignore=lambda folder, names: [
        name for name in names if name.startswith(".") or name.endswith((".md", ".html")) or name == "extract_diagrams.py"])
    for name, source in pages.items():
        (out / name).write_text(source, encoding="utf-8")
    sitemap = out / "sitemap.xml"
    listed = sitemap.read_text(encoding="utf-8")
    more = "".join(f"  <url><loc>{SITE}{name}</loc></url>\n" for name in new if f"{SITE}{name}<" not in listed)
    sitemap.write_text(listed.replace("</urlset>", more + "</urlset>"), encoding="utf-8")

    if not problems:  # otherwise the blanks left say the same again
        problems += [f"{page}: {count} × {mark}" for page, mark, count in site_release_check.pending(out)]
        problems += [f"{page}: {why}" for page, why in site_release_check.hidden(out)]
    return problems


def durations(sheet):
    """The settings of the durations given, as the service takes them. Refuses those that would erase later than they say."""
    given = {name: sheet.days("durations", name, least) for name, (_, least) in DURATIONS.items()
             if sheet.optional("durations", name)}
    for name, other in (("periods_days", "calls_days"), ("closed_accounts_days", "trial_addresses_days")):
        if name in given and other in given and given[name] < given[other]:
            raise ValueError(f"durations.{name} is at least durations.{other}: the service waits for the second to be erased")
    return given


def server_lines(sheet):
    """The settings of the service that make the published pages true, in the order they are set."""
    given = durations(sheet)
    for name in DURATIONS:
        sheet.get("durations", name)
    out = ["# Before the site is published: what its pages say of the durations is then true.",
           *(f"{setting}={given[name]}" for name, (setting, _) in DURATIONS.items()),
           f"# in filtermate-cloud-backup.service: BACKUP_MAX_DAYS={sheet.days('durations', 'server_backups_days')}",
           f"# in the task that pulls the copies:  PULL_MAX_DAYS={sheet.days('durations', 'outside_backups_days')}"]
    ready = {group: group not in sheet.left_out and sheet.date("reviewed", group) for group in ("legal", "terms")}
    later = []
    if ready["legal"]:
        later += [f"LEGAL_NOTICE_URL={SITE}{LEGAL[0][0]}", f"LEGAL_PRIVACY_URL={SITE}{LEGAL[1][0]}"]
    if ready["terms"]:
        later += [f"LEGAL_TERMS_URL={SITE}{TERMS[0]}", f"TERMS_VERSION={ready['terms'].isoformat()}", "CHECKOUT_CONSENT=true",
                  "# The next one needs the mail server (SMTP_HOST and the others): without it, the API does not start.",
                  "WITHDRAWAL_DAYS=14",
                  f"DISPLAY_TAX_PERCENT={sheet.get('terms', 'tax_percent')}" if sheet.vat else "TAX_ALERT=false"]
    waiting = [group for group, date in ready.items() if not date]
    if later:
        out += ["# Once the site is published, and the pages answer:", *later]
    if waiting:
        out.append(f"# Not given: the addresses of {' and '.join(waiting)}, left out of the site or not reviewed yet.")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--values", type=Path, default=SHEET, help=f"the sheet of values ({SHEET})")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--out", type=Path, help="the directory to write, new or empty")
    what.add_argument("--server-lines", action="store_true", help="print the settings of the service, and write nothing")
    args = parser.parse_args(argv)
    try:
        sheet = Sheet(args.values.expanduser())
        if args.server_lines:
            print("\n".join(server_lines(sheet)))
            return 0
        problems = build(sheet, args.out)
    except Missing as exc:
        print(f"NOT READY: the sheet does not give {exc}")
        return 1
    except (OSError, ValueError, configparser.Error) as exc:
        print(f"NOT BUILT: {exc}")
        return 1
    for problem in problems:
        print(f"NOT READY: {problem}")
    if problems:
        print(f"{len(problems)} thing(s) missing: {args.out} cannot be published")
        return 1
    if "legal" in sheet.left_out:
        print("WARNING: a site that opens accounts owes its visitors a legal notice and a privacy policy: they are left out")
    print(f"Site ready to publish in {args.out}" + (f", without: {', '.join(sorted(sheet.left_out))}" if sheet.left_out else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
