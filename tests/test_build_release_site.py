"""The site to publish: the blanks filled from one sheet, the drafts that wait left out, and nothing that leads to them.

It builds from website/ as it is, with values made up here.
"""
import configparser
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_release_site as tool  # noqa: E402
import check_release_promises as promises  # noqa: E402
import site_release_check  # noqa: E402

GIVEN = {"publisher": {"name": "Exemple & Fils", "legal_form_fr": "SAS au capital de 1 000 €", "legal_form_en": "SAS, capital €1,000",
                       "address": "1 rue de l’Exemple, 69000 Lyon", "phone": "01 00 00 00 00", "registration_fr": "SIREN 000 000 000",
                       "registration_en": "SIREN 000 000 000", "vat": "FR00000000000", "director": "Prénom Nom",
                       "contact_email": "contact@example.org"},
         "host": {"phone": "+357 00 000 000", "country_fr": "en France", "country_en": "France"},
         "durations": {"host_backups_days": "14"}, "reviewed": {"legal": "2026-12-01"}}
OPEN = {"site": {"sales": "open", "leave_out": "teams"}, "reviewed": {"terms": "2026-12-10"},
        "terms": {"mediator_name": "Médiateur Exemple", "mediator_address": "2 rue X, 75000 Paris", "mediator_site": "mediateur.example"}}
LEGAL = tool.DRAFTS["legal"]


def _sheet(folder, *layers):
    """The example of the repository, with ``layers`` ({section: {key: value}}) over it."""
    read = configparser.ConfigParser(interpolation=None)
    read.read(ROOT / "scripts" / "release_site.example.ini", encoding="utf-8")
    for layer in layers:
        read.read_dict(layer)
    path = folder / "sheet.ini"
    with open(path, "w", encoding="utf-8") as handle:
        read.write(handle)
    return path


def _built(folder, *layers):
    problems = tool.build(tool.Sheet(_sheet(folder, GIVEN, *layers)), folder / "site")
    return problems, lambda name: (folder / "site" / name).read_text(encoding="utf-8")


def _service(sales_open):
    return {"trial_units": 0, "speech": False, "sales_open": sales_open,
            "plans": [{"name": "Essentiel", "monthly_eur_cents_ex_tax": 900, "units": 300},
                      {"name": "Pro", "monthly_eur_cents_ex_tax": 2900, "units": 1500}]}


def test_the_example_says_what_is_missing_and_for_which_pages(tmp_path, capsys):
    assert tool.main(["--values", str(_sheet(tmp_path)), "--out", str(tmp_path / "site")]) == 1
    said = capsys.readouterr().out
    assert "publisher.name, for " + ", ".join(LEGAL) in said and "reviewed.legal" in said and "cannot be published" in said
    # What is asked is what only the publisher knows: no clause of a lawyer, no duration of the service.
    asked = set(re.findall(r"NOT READY: (\w+)\.", said))
    assert asked == {"publisher", "host", "durations", "reviewed"}
    assert re.findall(r"durations\.(\w+)", said) == ["host_backups_days"]


def test_a_site_without_its_drafts_leads_nowhere_to_them(tmp_path):
    problems, page = _built(tmp_path)
    assert problems == [] and site_release_check.pending(tmp_path / "site") == [] == site_release_check.hidden(tmp_path / "site")
    for name in tool.TERMS + ("teams.html", "equipes.fr.html"):
        assert not (tmp_path / "site" / name).exists()
        assert not [path.name for path in (tmp_path / "site").glob("*.html") if name in path.read_text(encoding="utf-8")], name
    assert "data-only" not in page("cloud.html") + page("cloud.fr.html")
    assert "à l’ouverture des ventes" in page("cloud.fr.html") and "once sales open" in page("cloud.html")
    # Every page, whatever its language, leads to the legal notice and to the privacy policy.
    for path in (tmp_path / "site").glob("*.html"):
        source = path.read_text(encoding="utf-8")
        notice, privacy = ("mentions-legales.fr.html", "confidentialite.fr.html") if '<html lang="fr"' in source else (
            "legal-notice.html", "privacy.html")
        if "<footer" in source:
            assert source.split("<footer")[-1].count(f'href="{notice}"') >= 1 <= source.split("<footer")[-1].count(f'href="{privacy}"'), path.name


def test_the_blanks_are_filled_in_both_languages(tmp_path):
    problems, page = _built(tmp_path)
    assert problems == []
    notice, french = page("legal-notice.html"), page("mentions-legales.fr.html")
    assert "Exemple &amp; Fils, SAS au capital de 1 000 €, 1 rue de l’Exemple" in french and "Exemple &amp; Fils, SAS, capital" in notice
    assert "Version du 1er décembre 2026." in french and "Version of 1 December 2026. It translates the <a" in notice
    assert "The French version prevails.</p>" in notice and '<span class="fm-mail">contact (arobase) example (point) org</span>' in french
    assert '<span class="fm-mail">contact (at) example (dot) org</span>' in notice
    privacy = page("confidentialite.fr.html")
    assert "Décompte de vos appels : 400 jours. Périodes payées ou offertes : 5 ans après" in privacy
    assert "celles de plus de 60 jours sont effacées ; la plus récente" in privacy and "remontent à 14 jours au plus" in privacy
    # What the service does not offer has no paragraph left, not even an empty one.
    for name in LEGAL:
        assert "reCAPTCHA" not in page(name) and "noindex" not in page(name) and not re.search(r"<p>\s*</p>|\[", page(name).split("<main")[1].split("</main>")[0])


def test_no_page_prints_an_address_robots_would_gather(tmp_path):
    """The contact form takes its place, in the pages as they are and in the site to publish, drafts included."""
    problems, _ = _built(tmp_path, OPEN, {"site": {"leave_out": ""}, "reviewed": {"teams": "2026-12-10"}})
    assert problems == []
    for folder in (ROOT / "website", tmp_path / "site"):
        for path in sorted(folder.glob("*.html")):
            source = path.read_text(encoding="utf-8")
            assert not tool.ADDRESS.findall(source) and "mailto:" not in source, path.name
            if "<footer" in source:
                lang = "fr" if '<html lang="fr"' in source else "en"
                assert f'href="https://filtermate.cloud/contact?lang={lang}"' in source.split("<footer")[-1], path.name
    assert not tool.ADDRESS.findall((ROOT / "README.md").read_text(encoding="utf-8"))


def test_a_page_that_prints_an_address_stops_the_build(tmp_path):
    website = tmp_path / "website"
    shutil.copytree(ROOT / "website", website, ignore=lambda folder, names: [name for name in names if name in ("assets", "videos")])
    page = website / "stories.html"
    page.write_text(page.read_text(encoding="utf-8").replace("</main>", "<p>someone@example.org</p></main>"), encoding="utf-8")
    problems = tool.build(tool.Sheet(_sheet(tmp_path, GIVEN)), tmp_path / "site", website)
    assert problems == ["stories.html: prints an email address, which robots gather: lead to the contact form instead"]


def test_sales_open_bring_the_terms_and_the_price_without_reserve(tmp_path):
    problems, page = _built(tmp_path, OPEN)
    assert problems == []
    assert "ouverture des ventes" not in page("cloud.fr.html") and "9 € <small><span>HT </span>par mois</small>" in page("cloud.fr.html")
    terms = page("cgv.fr.html")
    assert "10,80 € et 34,80 € toutes taxes comprises" in terms and "Médiateur Exemple, 2 rue X, 75000 Paris, mediateur.example" in terms and "{" not in terms.split("<main")[1].split("</main>")[0]
    assert "€10.80 and €34.80 per month including tax" in page("terms.html") and "Version of 10 December 2026" in page("terms.html")
    assert 'href="cgv.fr.html"' in page("cloud.fr.html")


@pytest.mark.parametrize("sales, layers", [(False, ()), (True, (OPEN,))])
def test_what_the_built_site_promises_is_what_the_service_offers(tmp_path, sales, layers):
    assert _built(tmp_path, *layers)[0] == []
    of_the_site = lambda descriptor: [line for line in promises.promises(ROOT, descriptor, tmp_path / "site") if "/site/" in line]
    assert of_the_site(_service(sales)) == []
    if sales:  # the same pages while the service still sells nothing
        assert len(of_the_site(_service(False))) >= 8


@pytest.mark.parametrize("layer, said", [
    ({"site": {"sales": "open"}}, "the terms of sale are left out"),
    ({"service": {"captcha": "yes"}}, "service.captcha_fr"),
    ({"reviewed": {"legal": ""}}, "reviewed.legal"),
    ({"site": {"leave_out": "terms"}}, "reviewed.teams"), ({"site": {"leave_out": "terms"}}, "while site.sales is closed"),
    ({"publisher": {"legal_form_en": ""}}, "publisher.legal_form_en"),
])
def test_a_site_that_is_not_ready_says_why(tmp_path, layer, said):
    problems, _ = _built(tmp_path, layer)
    assert any(said in problem for problem in problems), problems


@pytest.mark.parametrize("layer, said", [
    ({"durations": {"calls_days": "30"}}, "91 at least"), ({"reviewed": {"legal": "1 janvier"}}, "2027-01-31"),
    ({"site": {"leave_out": "cloud"}}, "legal, terms, teams"), ({"site": {"sales": "soon"}}, "open, closed"),
    ({"publisher": {"director": "TODO"}}, "publisher.director"), ({"publisher": {"address": "[à compléter]"}}, "publisher.address"),
    ({"publisher": {"phone": "[numéro]"}}, "publisher.phone"), ({"publisher": {"phone": "poste 12"}}, "a telephone number"),
    ({"publisher": {"vat": "non"}}, "a VAT number, or: none"), ({"publisher": {"vat": "none  # franchise"}}, "publisher.vat"),
    ({"publisher": {"contact_email": "à venir"}}, "an email address"), ({"reviewed": {"legal": "2999-01-01"}}, "still to come"),
    ({"durations": {"periods_days": "200"}}, "at least durations.calls_days"),
    ({"durations": {"closed_accounts_days": "400"}}, "at least durations.trial_addresses_days")])
def test_a_value_the_service_or_the_tool_refuses_builds_nothing(tmp_path, capsys, layer, said):
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN, layer)), "--out", str(tmp_path / "site")]) == 1
    assert said in capsys.readouterr().out


def test_a_publisher_who_charges_no_vat_says_so_everywhere(tmp_path):
    problems, page = _built(tmp_path, OPEN, {"publisher": {"vat": "none"}})
    assert problems == []
    for name in ("cloud.fr.html", "guide.fr.html", "cgv.fr.html", "mentions-legales.fr.html"):
        assert not re.search(r"\bHT\b|hors taxes|taxes comprises|taxes applicables|calcule la taxe", page(name)), name
        assert "293 B" in page(name) or name == "guide.fr.html"
    for name in ("cloud.html", "guide.html", "terms.html", "legal-notice.html"):
        assert not re.search(r"excl\. VAT|xclud(?:e|ing) tax|including tax|Applicable taxes|works out the tax", page(name)), name
    with_it = _built(tmp_path / "charged", OPEN)[1] if (tmp_path / "charged").mkdir() is None else None
    assert "293 B" not in with_it("cloud.fr.html") + with_it("terms.html") + with_it("mentions-legales.fr.html")


def test_a_clause_without_its_mediator_is_refused(tmp_path, capsys):
    sheet = _sheet(tmp_path, GIVEN, OPEN, {"terms": {"jurisdiction_fr": "Le tribunal du siège."}})
    assert tool.main(["--values", str(sheet), "--out", str(tmp_path / "site")]) == 1
    assert "{mediator}" in capsys.readouterr().out


def test_leaving_the_legal_pages_out_is_said_aloud(tmp_path, capsys):
    sheet = _sheet(tmp_path, GIVEN, {"site": {"leave_out": "legal, terms, teams"}})
    assert tool.main(["--values", str(sheet), "--out", str(tmp_path / "site")]) == 0
    assert "WARNING" in capsys.readouterr().out
    assert tool.main(["--values", str(sheet), "--server-lines"]) == 0
    said = capsys.readouterr().out
    assert "LEGAL_" not in said and "legal and terms" in said and "KEEP_CALLS_DAYS=400" in said


def test_nothing_is_written_over(tmp_path, capsys):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "mine.txt").write_text("x", encoding="utf-8")
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN)), "--out", str(tmp_path / "site")]) == 1
    assert "is not empty" in capsys.readouterr().out and len(list((tmp_path / "site").iterdir())) == 1


def test_the_settings_of_the_service_are_those_the_pages_say(tmp_path, capsys):
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN)), "--server-lines"]) == 0
    closed = capsys.readouterr().out
    assert "KEEP_CALLS_DAYS=400\n" in closed and "KEEP_UNCONFIRMED_DAYS=30\n" in closed and "TERMS" not in closed
    # The addresses of the pages come after the durations: they are set once the pages answer.
    assert closed.index("KEEP_CALLS_DAYS") < closed.index("Once the site is published") < closed.index("LEGAL_PRIVACY_URL")
    assert tool.main(["--values", str(_sheet(tmp_path, GIVEN, OPEN)), "--server-lines"]) == 0
    opened = capsys.readouterr().out
    for line in ("LEGAL_TERMS_URL=https://www.filtermate.cloud/cgv.fr.html", "TERMS_VERSION=2026-12-10", "WITHDRAWAL_DAYS=14",
                 "CHECKOUT_CONSENT=true", "DISPLAY_TAX_PERCENT=20"):
        assert line + "\n" in opened, line
    assert opened.index("SMTP_HOST") < opened.index("WITHDRAWAL_DAYS=14")


def test_every_blank_of_the_pages_has_a_text(tmp_path):
    """A key misspelt in a page would only be seen on the day the site is published."""
    problems, _ = _built(tmp_path, OPEN, {"site": {"leave_out": ""}, "reviewed": {"teams": "2026-12-11"}})
    assert problems == []


@pytest.mark.skipif(not shutil.which("bash") or not shutil.which("git"), reason="needs bash and git")
def test_a_rehearsal_starts_on_a_commit_and_in_a_new_directory(tmp_path):
    script = "scripts/rehearse_release.sh"
    source = (ROOT / script).read_text(encoding="utf-8")
    commands = [line for line in source.splitlines() if not line.lstrip().startswith("#")]
    pushes = [line for line in commands if re.search(r"\bpush\b", line) and "echo" not in line]
    assert len(pushes) == 1 and "remote set-url --push origin no-push-in-a-rehearsal" in pushes[0], pushes
    tree = tmp_path / "tree"
    (tree / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / script, tree / script)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    for folder, said in ((tmp_path, "name a new directory"), (tmp_path / "new", "left to commit")):
        done = subprocess.run(["bash", str(tree / script), str(folder)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 2 and said in done.stdout, done
    assert not (tmp_path / "new").exists()
